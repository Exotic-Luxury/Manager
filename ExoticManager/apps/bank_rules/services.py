"""Deterministic statement classification and transactionally staged cash documents."""

from decimal import Decimal, localcontext
from typing import Any
from uuid import UUID

from django.db import transaction
from django.http import Http404
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.bank_and_cash_accounts.models import BankAccount
from apps.bank_rules.models import (
    AllocationMode,
    AmountMatcher,
    BankRule,
    BankRuleLine,
    BankStatementRow,
    Direction,
)
from apps.businesses.access import lock_business, require_module
from apps.businesses.models import Business
from apps.common.cash_services import PAYMENT, RECEIPT, save_cash
from apps.common.catalog import validate_instance
from apps.common.concurrency import require_version
from apps.common.money import checked_amount, quantize_amount
from apps.users.models import User


def rule_snapshot(rule: BankRule) -> dict[str, Any]:
    return {**model_snapshot(rule), "lines": [model_snapshot(line) for line in rule.lines.all()]}


def audit(record: Any, actor: User, action: str, before: dict | None, after: dict | None) -> None:
    record_change(
        business=record.business,
        actor=actor,
        resource="bank_rules",
        object_id=record.pk,
        version=record.version,
        action=action,
        before=before,
        after=after,
    )


def validate_allocation_lines(lines: list[dict[str, Any]]) -> None:
    if not lines or len(lines) > 20:
        raise ValidationError("Incluya de una a veinte imputaciones.")
    percentages = sum(
        (line["amount"] for line in lines if line["mode"] == AllocationMode.PERCENT), Decimal(0)
    )
    if percentages and percentages != 100:
        raise ValidationError("Los porcentajes deben sumar 100%.")


@transaction.atomic
def save_rule(
    business: Business, actor: User, data: dict[str, Any], key: UUID | None = None, version: int = 1
) -> BankRule:
    business = lock_business(actor, business, "bank_rules")
    rule = (
        BankRule.objects.select_for_update().filter(business=business, pk=key).first()
        if key
        else BankRule(business=business)
    )
    if rule is None:
        raise Http404
    before = rule_snapshot(rule) if key else None
    if key:
        require_version(rule.version, version)
        rule.version += 1
    values = dict(data)
    lines = values.pop("lines", None)
    for name, value in values.items():
        setattr(rule, name, value)
    validate_instance(rule)
    rule.save()
    if lines is not None:
        validate_allocation_lines(lines)
        rule.lines.all().delete()
        for i, line_data in enumerate(lines, 1):
            line = BankRuleLine(business=business, rule=rule, position=i, **line_data)
            validate_instance(line)
            line.save()
    elif not rule.lines.exists():
        raise ValidationError("Incluya al menos una imputación.")
    else:
        for line in rule.lines.all():
            validate_instance(line)
    audit(rule, actor, "updated" if key else "created", before, rule_snapshot(rule))
    return rule


def matches(rule: BankRule, row: BankStatementRow) -> bool:
    if not rule.is_active or rule.direction != (Direction.RECEIPT if row.amount > 0 else Direction.PAYMENT):
        return False
    if rule.bank_account_id and rule.bank_account_id != row.bank_account_id:
        return False
    value = abs(row.amount)
    if rule.amount_matcher == AmountMatcher.EXACT and value != rule.amount:
        return False
    if rule.amount_matcher == AmountMatcher.MORE_THAN and value <= rule.amount:
        return False
    if rule.amount_matcher == AmountMatcher.LESS_THAN and value >= rule.amount:
        return False
    return bool(rule.conditions) and all(
        term.casefold() in row.description.casefold() for term in rule.conditions
    )


def allocate(rule: BankRule, row: BankStatementRow) -> tuple[list[dict[str, Any]], Decimal]:
    precision = row.bank_account.currency.currency.decimal_places
    total = abs(row.amount)
    checked_amount(total, precision)
    lines = list(rule.lines.all())
    fixed = sum((line.amount for line in lines if line.mode == AllocationMode.FIXED), Decimal(0))
    remaining = total - fixed
    if remaining < 0:
        raise ValidationError("Las imputaciones fijas superan el movimiento.")
    percents = [line for line in lines if line.mode == AllocationMode.PERCENT]
    if not percents and remaining:
        raise ValidationError("Las imputaciones fijas no cubren el movimiento.")
    if percents and sum((line.amount for line in percents), Decimal(0)) != 100:
        raise ValidationError("Los porcentajes deben sumar 100%.")
    direct: list[dict[str, Any]] = []
    advance = Decimal(0)
    allocated_percent = Decimal(0)
    last = percents[-1].pk if percents else None
    for line in lines:
        if line.mode == AllocationMode.FIXED:
            value = line.amount
            checked_amount(value, precision)
        elif line.pk == last:
            value = remaining - allocated_percent
        else:
            with localcontext() as context:
                context.prec = 64
                value = min(
                    remaining - allocated_percent, quantize_amount(remaining * line.amount / 100, precision)
                )
            allocated_percent += value
        if value <= 0:
            continue
        if line.account is not None:
            if not line.account.is_active or (line.project is not None and not line.project.is_active):
                raise ValidationError("La regla contiene una cuenta o proyecto inactivo.")
            direct.append(
                {
                    "account": line.account,
                    "project": line.project,
                    "description": line.description or row.description,
                    "amount": value,
                }
            )
        else:
            advance += value
    if sum((line["amount"] for line in direct), Decimal(0)) + advance != total:
        raise ValidationError("La imputación no cubre el importe del extracto.")
    return direct, advance


def suggestions(row: BankStatementRow) -> list[BankRule]:
    rules = BankRule.objects.filter(
        business=row.business,
        is_active=True,
        direction=Direction.RECEIPT if row.amount > 0 else Direction.PAYMENT,
    ).prefetch_related("lines")
    return [rule for rule in rules if matches(rule, row)]


@transaction.atomic
def import_rows(
    business: Business, actor: User, bank: BankAccount, rows: list[dict[str, Any]]
) -> list[BankStatementRow]:
    business = lock_business(actor, business, "bank_rules")
    require_module(actor, business, "bank_and_cash_accounts")
    if bank.business_id != business.pk or not bank.is_active:
        raise ValidationError("Seleccione una cuenta bancaria activa.")
    result = []
    for data in rows:
        checked_amount(abs(data["amount"]), bank.currency.currency.decimal_places)
        if not data["amount"] or not data["external_id"].strip():
            raise ValidationError("Cada movimiento requiere identificador e importe no nulo.")
        existing = BankStatementRow.objects.filter(
            business=business, bank_account=bank, external_id=data["external_id"]
        ).first()
        if existing:
            if any(getattr(existing, key) != value for key, value in data.items()):
                raise ValidationError("El identificador bancario ya existe con otros datos.")
            result.append(existing)
            continue
        row = BankStatementRow(business=business, bank_account=bank, **data)
        validate_instance(row)
        row.save()
        audit(row, actor, "statement_imported", None, model_snapshot(row))
        result.append(row)
    return result


@transaction.atomic
def apply_rule(business: Business, actor: User, key: UUID, rule_id: UUID, version: int) -> BankStatementRow:
    business = lock_business(actor, business, "bank_rules")
    require_module(actor, business, "bank_and_cash_accounts")
    row = (
        BankStatementRow.objects.select_for_update()
        .filter(business=business, pk=key)
        .select_related("bank_account__currency")
        .first()
    )
    if row is None:
        raise Http404
    spec = RECEIPT if row.amount > 0 else PAYMENT
    require_module(actor, business, spec.resource, write=True)
    if row.rule_id == rule_id and (row.receipt_id or row.payment_id):
        return row
    require_version(row.version, version)
    if row.rule_id:
        raise ValidationError("El movimiento ya está asociado a un documento.")
    rule = BankRule.objects.select_for_update().filter(business=business, pk=rule_id).first()
    if rule is None or not matches(rule, row):
        raise ValidationError("La regla no coincide con este movimiento.")
    direct, advance = allocate(rule, row)
    before = model_snapshot(row)
    doc = save_cash(
        spec=spec,
        business=business,
        actor=actor,
        data={
            "reference": row.external_id,
            "description": (row.description + (" · " + rule.other_contact if rule.other_contact else ""))[
                :255
            ],
            "division": rule.division,
            "document_date": row.document_date,
            "currency": row.bank_account.currency,
            "bank_account": row.bank_account,
            "party": rule.customer if spec.sale else rule.supplier,
            "advance_amount": advance,
            "lines": direct,
            "allocations": [],
        },
    )
    if spec.sale:
        row.receipt = doc
    else:
        row.payment = doc
    row.rule = rule
    row.version += 1
    row.save()
    audit(row, actor, "statement_applied", before, model_snapshot(row))
    return row


@transaction.atomic
def discard_application(
    business: Business, actor: User, key: UUID, version: int, document_version: int
) -> BankStatementRow:
    from apps.common.document_services import delete_document

    business = lock_business(actor, business, "bank_rules")
    row = BankStatementRow.objects.select_for_update().filter(business=business, pk=key).first()
    if row is None:
        raise Http404
    require_version(row.version, version)
    doc = row.receipt or row.payment
    if doc is None or doc.status != "draft":
        raise ValidationError("Solo puede descartar un borrador generado por la regla.")
    spec = RECEIPT if row.receipt_id else PAYMENT
    require_module(actor, business, spec.resource, write=True)
    before = model_snapshot(row)
    row.rule = None
    row.receipt = None
    row.payment = None
    row.version += 1
    row.save()
    delete_document(spec=spec, business=business, actor=actor, key=doc.pk, version=document_version)
    audit(row, actor, "statement_discarded", before, model_snapshot(row))
    return row
