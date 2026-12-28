from datetime import date
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import lock_business, require_owner
from apps.businesses.models import Business
from apps.common.catalog import get_locked_record, validate_instance
from apps.journal_entries.services import ledger_input
from apps.ledger.models import Posting, SequenceKind, SourceKind
from apps.ledger.services import (
    check_historical_date,
    next_reference,
    open_period,
    post_document,
    reverse_posting,
)
from apps.opening_balances.models import OpeningBalanceImport, OpeningBalanceLine
from apps.opening_balances.stock_services import (
    apply_inventory,
    prepare_inventory,
    prepare_inventory_reversal,
    reverse_inventory,
)
from apps.users.models import User


def snapshot(data: OpeningBalanceImport) -> dict[str, Any]:
    return {**model_snapshot(data), "lines": [model_snapshot(line) for line in data.lines.all()],
            "inventory": [{**model_snapshot(item), "locations": [model_snapshot(row) for row in item.locations.all()],
                           "commitments": [model_snapshot(row) for row in item.commitments.all()]} for item in data.inventory_items.all()]}


@transaction.atomic
def create_opening_balance(
    *, business: Business, actor: User, effective_date: date, description: str, lines: list[dict[str, Any]], inventory: list[dict[str, Any]] | None = None
) -> OpeningBalanceImport:
    business = lock_business(actor, business, "opening_balances")
    require_owner(actor, business)
    if (
        OpeningBalanceImport.objects.filter(business=business).exists()
        or Posting.objects.filter(business=business).exists()
    ):
        raise ValidationError("El saldo inicial se registra una sola vez, antes de otros movimientos.")
    inventory = inventory or []
    if (lines and len(lines) < 2) or len(lines) > 200 or (not lines and not inventory):
        raise ValidationError("Defina entre dos y 200 partidas o un saldo inicial de inventario sin valor.")
    open_period(business, effective_date)
    check_historical_date(business, effective_date)
    if inventory and effective_date > timezone.localdate():
        raise ValidationError("La fecha de apertura física no puede ser futura.")
    opening = OpeningBalanceImport.objects.create(
        business=business, effective_date=effective_date, description=description, created_by=actor
    )
    for position, data in enumerate(lines, 1):
        line = OpeningBalanceLine(business=business, opening_balance=opening, position=position, **data)
        validate_instance(line)
        line.save()
    prepare_inventory(opening, inventory)
    posting = post_document(
        business=business, actor=actor, resource="opening_balances", source_kind=SourceKind.OPENING_BALANCE,
        document_id=opening.pk, effective_date=effective_date, description=description,
        lines=[ledger_input(line) for line in opening.lines.all()],
    ) if lines else None
    opening.source = posting.source if posting else None
    opening.reference = posting.reference if posting else next_reference(business, SequenceKind.OPENING_BALANCE)
    opening.stock_finalized = bool(inventory)
    opening.save(update_fields=["source", "reference", "stock_finalized", "updated_at"])
    if inventory:
        apply_inventory(opening, posting)
    record_change(
        business=business,
        actor=actor,
        resource="opening_balances",
        object_id=opening.pk,
        version=opening.version,
        action="posted",
        before=None,
        after=snapshot(opening),
        event_type="opening_balance_posted",
    )
    return opening


@transaction.atomic
def reverse_opening_balance(
    *, business: Business, actor: User, entry_id: UUID, version: int, effective_date: date, reason: str
) -> OpeningBalanceImport:
    business = lock_business(actor, business, "opening_balances")
    require_owner(actor, business)
    opening = get_locked_record(OpeningBalanceImport, business, entry_id, version)
    if opening.source is None and not opening.stock_finalized:
        raise ValidationError("El saldo inicial aún no está contabilizado.")
    before = snapshot(opening)
    if opening.stock_finalized:
        if opening.stock_reversal_date is not None or effective_date < opening.effective_date or effective_date > timezone.localdate():
            raise ValidationError("La fecha o el estado de reversión de inventario son inválidos.")
        open_period(business, effective_date)
        prepared = prepare_inventory_reversal(opening, effective_date)
        opening.stock_reversal_date = effective_date
    else:
        prepared = None
    posting = reverse_posting(
        business=business,
        actor=actor,
        resource="opening_balances",
        source=opening.source,
        effective_date=effective_date,
        description=reason,
    ) if opening.source else None
    opening.version += 1
    opening.save(update_fields=["version", "stock_reversal_date", "updated_at"])
    if prepared is not None:
        reverse_inventory(opening, effective_date, prepared, posting)
    record_change(
        business=business,
        actor=actor,
        resource="opening_balances",
        object_id=opening.pk,
        version=opening.version,
        action="reversed",
        before=before,
        after=snapshot(opening),
        event_type="opening_balance_reversed",
    )
    return opening
