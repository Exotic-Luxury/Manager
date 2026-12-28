from decimal import Decimal

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.businesses.access import lock_business
from apps.common.money import checked_amount, quantize_amount
from apps.ledger.models import Posting
from apps.payslips.models import PayrollKind, Payslip
from apps.specialized.party_services import EntryDimensions, adjust_rounding, party_entry, validate_party
from apps.specialized.services import Entry, post_specialized
from apps.users.models import User


@transaction.atomic
def post_payslip(document: Payslip, actor: User, kind: str) -> Posting:
    lock_business(actor, document.business, "payslips")
    party = document.employee
    validate_party(party, actor)
    if document.period_end > document.document_date:
        raise ValidationError("El fin del período no puede ser posterior a la fecha de nómina.")
    entries = []
    totals = {kind: Decimal(0) for kind in PayrollKind.values}
    for line in document.lines.select_related("item"):
        item = line.item
        if not item.is_active:
            raise ValidationError("Seleccione conceptos de nómina activos.")
        amount = checked_amount(
            quantize_amount(line.quantity * line.unit_price, party.currency.currency.decimal_places),
            party.currency.currency.decimal_places,
        )
        if amount <= 0:
            raise ValidationError("Cada concepto requiere un importe positivo.")
        totals[item.kind] += amount
        dimensions: EntryDimensions = {
            "division_id": line.division_id,
            "project_id": line.project_id,
            "description": line.description or item.name,
        }
        if item.expense_account_id:
            entries.append(
                Entry(item.expense_account_id, debit=amount, currency_id=party.currency_id, **dimensions)
            )
        if item.liability_account_id:
            if item.liability_account_id == party.control_account_id:
                raise ValidationError("El concepto no puede utilizar la cuenta de control del empleado.")
            if item.kind == PayrollKind.CONTRIBUTION:
                liability_dimensions: EntryDimensions = {**dimensions, "division_id": party.division_id}
                entries.append(
                    Entry(
                        item.liability_account_id,
                        credit=amount,
                        currency_id=party.currency_id,
                        **liability_dimensions,
                    )
                )
            else:
                entries.append(
                    Entry(
                        item.liability_account_id, credit=amount, currency_id=party.currency_id, **dimensions
                    )
                )
    document.earnings = totals[PayrollKind.EARNING]
    document.deductions = totals[PayrollKind.DEDUCTION]
    document.contributions = totals[PayrollKind.CONTRIBUTION]
    document.net_amount = document.earnings - document.deductions
    if document.net_amount < 0:
        raise ValidationError("Las deducciones superan los devengos.")
    entries.append(party_entry(party, credit=document.net_amount))
    adjust_rounding(document.business, party.currency, document.document_date, entries, party)
    return post_specialized(document, actor, kind, entries)
