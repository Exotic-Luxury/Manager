from decimal import Decimal
from uuid import UUID

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.business_settings.models import BusinessSettings
from apps.businesses.access import lock_business
from apps.common.money import checked_amount, quantize_amount
from apps.expense_claims.models import ExpenseClaim
from apps.ledger.models import AccountRole, Posting
from apps.specialized.party_services import EntryDimensions, adjust_rounding, party_entry, validate_party
from apps.specialized.services import Entry, post_specialized
from apps.taxes.services import calculate_tax
from apps.users.models import User


@transaction.atomic
def post_claim(document: ExpenseClaim, actor: User, kind: str) -> Posting:
    business = lock_business(actor, document.business, "expense_claims")
    party = document.employee or document.payer
    if party is None:
        raise ValidationError("Seleccione un acreedor.")
    validate_party(party, actor)
    currency = party.currency
    entries = []
    document.net_amount = Decimal(0)
    for line in document.lines.select_related("account", "tax_code"):
        if line.account.role != AccountRole.GENERAL or line.account_id == party.control_account_id:
            raise ValidationError("La partida requiere una cuenta general diferente al control del tercero.")
        amount = checked_amount(
            quantize_amount(line.quantity * line.unit_price, currency.currency.decimal_places),
            currency.currency.decimal_places,
        )
        if amount <= 0:
            raise ValidationError("Cada partida requiere un importe positivo.")
        dimensions: EntryDimensions = {
            "division_id": line.division_id,
            "project_id": line.project_id,
            "description": line.description,
        }
        base_amount = net_amount = amount
        if line.tax_code:
            tax = calculate_tax(
                business=business,
                tax_code=line.tax_code,
                currency=currency,
                effective_date=document.document_date,
                amount=amount,
                amount_includes_tax=document.amount_includes_tax,
            )
            base_amount = Decimal(tax["base_amount"])
            net_amount = Decimal(tax["total_amount"])
            for component in tax["components"]:
                value = Decimal(component["amount"])
                if not value:
                    continue
                if component["account_id"] is None:
                    raise ValidationError("Configure la cuenta del componente tributario.")
                entries.append(
                    Entry(
                        UUID(component["account_id"]),
                        debit=max(value, Decimal(0)),
                        credit=max(-value, Decimal(0)),
                        currency_id=currency.pk,
                        **dimensions,
                    )
                )
                if tax["reverse_charge"]:
                    settings = BusinessSettings.objects.get(business=business)
                    if not settings.reverse_charge_account_id:
                        raise ValidationError("Configure la cuenta de inversión del sujeto pasivo.")
                    entries.append(
                        Entry(
                            settings.reverse_charge_account_id,
                            debit=max(-value, Decimal(0)),
                            credit=max(value, Decimal(0)),
                            currency_id=currency.pk,
                            **dimensions,
                        )
                    )
        entries.append(Entry(line.account_id, debit=base_amount, currency_id=currency.pk, **dimensions))
        document.net_amount += net_amount
    entries.append(party_entry(party, credit=document.net_amount))
    adjust_rounding(business, currency, document.document_date, entries, party)
    return post_specialized(document, actor, kind, entries)
