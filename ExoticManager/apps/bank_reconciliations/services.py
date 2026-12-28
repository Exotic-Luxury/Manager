from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from uuid import UUID

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q, QuerySet, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.bank_reconciliations.models import BankReconciliation, ReconciliationLine
from apps.businesses.access import lock_business, require_module
from apps.businesses.models import Business
from apps.common.catalog import get_locked_record
from apps.common.document_models import DocumentStatus
from apps.ledger.models import PostingLine
from apps.users.models import User

RESOURCE = "bank_reconciliations"
ZERO = Decimal(0)


def candidates(doc: BankReconciliation) -> QuerySet[PostingLine]:
    return PostingLine.objects.filter(
        business=doc.business,
        account_id=doc.bank_account.account_id,
        posting__is_finalized=True,
        posting__effective_date__lte=doc.statement_date,
    )


def previous_clearings(doc: BankReconciliation) -> QuerySet[ReconciliationLine]:
    return ReconciliationLine.objects.filter(
        document__bank_account_id=doc.bank_account_id,
        document__business_id=doc.business_id,
        document__statement_date__lt=doc.statement_date,
        document__status=DocumentStatus.POSTED,
        is_cleared=True,
    )


def movements(doc: BankReconciliation) -> QuerySet[PostingLine]:
    current = ReconciliationLine.objects.filter(document=doc, posting_line_id=OuterRef("pk"))
    previous = previous_clearings(doc).filter(posting_line_id=OuterRef("pk"))
    rows = candidates(doc).annotate(previously_cleared=Exists(previous))
    if doc.status == DocumentStatus.DRAFT:
        rows = rows.annotate(is_cleared=Exists(current.filter(is_cleared=True)) | Exists(previous))
    else:
        rows = rows.filter(Exists(current)).annotate(is_cleared=Exists(current.filter(is_cleared=True)))
    return rows.select_related("posting__source").order_by(
        "-posting__effective_date", "posting__reference", "position", "id"
    )


@dataclass(frozen=True)
class ReconciliationTotals:
    book_balance: Decimal
    cleared_balance: Decimal
    pending_deposits: Decimal
    pending_withdrawals: Decimal
    difference: Decimal


def check_bank_cutoff(business: Business, account_ids: set[UUID], effective_date: date) -> None:
    if BankReconciliation.objects.filter(
        business=business,
        bank_account__account_id__in=account_ids,
        status=DocumentStatus.POSTED,
        statement_date__gte=effective_date,
    ).exists():
        raise ValidationError(
            "La fecha pertenece a un extracto conciliado. Revierta primero la conciliación correspondiente o use una fecha posterior."
        )


def difference(statement: Decimal, cleared: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = 64
        return statement - cleared


def totals(doc: BankReconciliation) -> ReconciliationTotals:
    if doc.status != DocumentStatus.DRAFT:
        return ReconciliationTotals(
            doc.book_balance,
            doc.cleared_balance,
            doc.pending_deposits,
            doc.pending_withdrawals,
            difference(doc.statement_balance, doc.cleared_balance),
        )
    amounts = (
        movements(doc)
        .order_by()
        .aggregate(
            book=Sum(F("debit") - F("credit"), default=ZERO),
            cleared=Sum(F("debit") - F("credit"), filter=Q(is_cleared=True), default=ZERO),
            deposits=Sum("debit", filter=Q(is_cleared=False), default=ZERO),
            withdrawals=Sum("credit", filter=Q(is_cleared=False), default=ZERO),
        )
    )
    return ReconciliationTotals(
        amounts["book"],
        amounts["cleared"],
        amounts["deposits"],
        amounts["withdrawals"],
        difference(doc.statement_balance, amounts["cleared"]),
    )


def audit(doc: BankReconciliation, actor: User, action: str, before: dict, **details: object) -> None:
    record_change(
        business=doc.business,
        actor=actor,
        resource=RESOURCE,
        object_id=doc.pk,
        version=doc.version,
        action=action,
        before=before,
        after={**model_snapshot(doc), **details},
    )


@transaction.atomic
def select_movements(
    *, business: Business, actor: User, key: UUID, version: int, ids: list[UUID], cleared: bool
) -> BankReconciliation:
    business = lock_business(actor, business, RESOURCE)
    require_module(actor, business, "bank_and_cash_accounts")
    doc = get_locked_record(BankReconciliation, business, key, version)
    if doc.status != DocumentStatus.DRAFT:
        raise ValidationError("Solo puede seleccionar movimientos de un borrador.")
    selected = set(ids)
    if (
        len(selected) != len(ids)
        or set(candidates(doc).filter(pk__in=selected).values_list("pk", flat=True)) != selected
    ):
        raise ValidationError(
            "Los movimientos deben ser únicos y corresponder al banco y la fecha del extracto."
        )
    if not cleared and previous_clearings(doc).filter(posting_line_id__in=selected).exists():
        raise ValidationError("El movimiento ya está conciliado en un extracto anterior.")
    before = model_snapshot(doc)
    if cleared:
        ReconciliationLine.objects.bulk_create(
            [
                ReconciliationLine(business=business, document=doc, posting_line_id=line_id)
                for line_id in selected
            ],
            ignore_conflicts=True,
        )
    else:
        doc.lines.filter(posting_line_id__in=selected).delete()
    doc.version += 1
    doc.save(update_fields=["version", "updated_at"])
    audit(
        doc,
        actor,
        "selection_updated",
        before,
        selected_line_ids=[str(value) for value in ids],
        is_cleared=cleared,
    )
    return doc


@transaction.atomic
def change_status(
    *, business: Business, actor: User, key: UUID, version: int, reverse: bool = False, reason: str = ""
) -> BankReconciliation:
    business = lock_business(actor, business, RESOURCE)
    require_module(actor, business, "bank_and_cash_accounts")
    doc = get_locked_record(BankReconciliation, business, key, version)
    before = model_snapshot(doc)
    latest = (
        BankReconciliation.objects.filter(
            business=business, bank_account=doc.bank_account, status=DocumentStatus.POSTED
        )
        .order_by("-statement_date")
        .first()
    )
    if reverse:
        if not reason.strip():
            raise ValidationError("Ingrese el motivo de la reversión.")
        if doc.status != DocumentStatus.POSTED or latest is None or latest.pk != doc.pk:
            raise ValidationError("Revierta primero la conciliación más reciente de esta cuenta.")
        doc.status = DocumentStatus.REVERSED
    else:
        if doc.status != DocumentStatus.DRAFT or (latest and doc.statement_date <= latest.statement_date):
            raise ValidationError("La fecha debe ser posterior al último extracto conciliado.")
        if doc.statement_date > timezone.localdate():
            raise ValidationError("La fecha del extracto no puede ser futura.")
        result = totals(doc)
        if result.difference:
            raise ValidationError(
                f"La diferencia del extracto es {result.difference}. Revise los movimientos seleccionados."
            )
        # Include each movement in the confirmed snapshot, even those still pending.
        existing = set(doc.lines.values_list("posting_line_id", flat=True))
        ReconciliationLine.objects.bulk_create(
            [
                ReconciliationLine(
                    business=business,
                    document=doc,
                    posting_line_id=row.pk,
                    is_cleared=bool(getattr(row, "is_cleared")),
                )
                for row in movements(doc)
                if row.pk not in existing
            ],
            batch_size=1000,
        )
        doc.book_balance = result.book_balance
        doc.cleared_balance = result.cleared_balance
        doc.pending_deposits = result.pending_deposits
        doc.pending_withdrawals = result.pending_withdrawals
        doc.status = DocumentStatus.POSTED
    doc.version += 1
    doc.save()
    audit(doc, actor, "reversed" if reverse else "posted", before, **({"reason": reason} if reverse else {}))
    return doc
