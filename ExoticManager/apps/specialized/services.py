from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import lock_business
from apps.currencies.services import ensure_base_currency
from apps.ledger.models import Posting, PostingLine, SourceKind
from apps.ledger.services import LineInput, post_document, reverse_posting
from apps.specialized.models import (
    DimensionAllocation,
    ExpectedPostingLine,
    SpecializedDocument,
    SpecializedSource,
)
from apps.specialized.registry import SOURCES
from apps.users.models import User


@dataclass(frozen=True)
class Entry:
    account_id: UUID
    debit: Decimal = Decimal(0)
    credit: Decimal = Decimal(0)
    division_id: UUID | None = None
    project_id: UUID | None = None
    dimension_kind: str = ""
    dimension_id: UUID | None = None
    source_line_id: UUID | None = None
    currency_id: UUID | None = None
    description: str = ""


def audit(
    document: SpecializedDocument, actor: User, resource: str, action: str, before: dict | None
) -> None:
    record_change(
        business=document.business,
        actor=actor,
        resource=resource,
        object_id=document.pk,
        version=document.version,
        action=action,
        before=before,
        after=model_snapshot(document),
    )


@transaction.atomic
def post_specialized(document: SpecializedDocument, actor: User, kind: str, entries: list[Entry]) -> Posting:
    resource, model = SOURCES[kind]
    if document._meta.label_lower != model.lower():
        raise ValidationError("La fuente contable no corresponde al documento.")
    business = lock_business(actor, document.business, resource)
    if document.status != "draft" or document.source_id:
        raise ValidationError("Solo se pueden contabilizar borradores.")
    base = ensure_base_currency(business)
    before = model_snapshot(document)
    positive_entries = [row for row in entries if row.debit or row.credit]
    lines = [
        LineInput(
            source_line_id=row.source_line_id or uuid4(),
            account_id=row.account_id,
            currency_id=row.currency_id or base.pk,
            debit=row.debit,
            credit=row.credit,
            division_id=row.division_id,
            project_id=row.project_id,
            description=row.description or document.description,
            position=index,
        )
        for index, row in enumerate(positive_entries, 1)
    ]
    posting = post_document(
        business=business,
        actor=actor,
        resource=resource,
        source_kind=SourceKind(kind),
        document_id=document.pk,
        effective_date=document.document_date,
        description=document.description,
        lines=lines,
        legacy_reference=document.reference or None,
    )
    operation = SpecializedSource.objects.create(
        business=business, source=posting.source, resource=resource, document_id=document.pk
    )
    ExpectedPostingLine.objects.bulk_create(
        [
            ExpectedPostingLine(
                business=business,
                operation=operation,
                source_line_id=row.source_line_id,
                position=row.position,
                account_id=row.account_id,
                currency_id=row.currency_id,
                debit=row.debit,
                credit=row.credit,
                division_id=row.division_id,
                project_id=row.project_id,
                dimension_kind=entry.dimension_kind,
                dimension_id=entry.dimension_id,
            )
            for row, entry in zip(lines, positive_entries, strict=True)
        ]
    )
    positions = {row.position: row for row in posting.lines.all()}
    DimensionAllocation.objects.bulk_create(
        [
            DimensionAllocation(
                business=business,
                posting_line=positions[index],
                kind=row.dimension_kind,
                object_id=row.dimension_id,
            )
            for index, row in enumerate(positive_entries, 1)
            if row.dimension_id and row.dimension_kind
        ]
    )
    document.source = posting.source
    document.status = "posted"
    document.posted_at = timezone.now()
    document.total_base = posting.lines.aggregate(total=Sum("debit_base"))["total"]
    document.version += 1
    if not document.reference:
        document.reference = posting.reference
    document.save()
    audit(document, actor, resource, "posted", before)
    return posting


@transaction.atomic
def reverse_specialized(
    document: SpecializedDocument, actor: User, kind: str, effective_date: Any, reason: str
) -> Posting:
    resource, _ = SOURCES[kind]
    business = lock_business(actor, document.business, resource)
    if document.status != "posted" or document.source is None:
        raise ValidationError("El documento no está contabilizado.")
    before = model_snapshot(document)
    posting = reverse_posting(
        business=business,
        actor=actor,
        resource=resource,
        source=document.source,
        effective_date=effective_date,
        description=reason,
    )
    document.status = "reversed"
    document.version += 1
    document.save(update_fields=["status", "version", "updated_at"])
    audit(document, actor, resource, "reversed", before)
    return posting


def copy_reversal_allocations(original: Posting, reversal: Posting) -> None:
    target = {line.source_line_id: line for line in reversal.lines.all()}
    rows = DimensionAllocation.objects.filter(posting_line__posting=original).select_related("posting_line")
    DimensionAllocation.objects.bulk_create(
        [
            DimensionAllocation(
                business=original.business,
                posting_line=target[row.posting_line.source_line_id],
                kind=row.kind,
                object_id=row.object_id,
            )
            for row in rows
        ]
    )
    copy_additional_reversal_allocations(original, target)


def copy_additional_reversal_allocations(original: Posting, target: dict[UUID, PostingLine]) -> None:
    from apps.capital_accounts.models import CapitalAllocation
    from apps.investments.models import InvestmentMovement

    CapitalAllocation.objects.bulk_create(
        [
            CapitalAllocation(
                business=original.business,
                posting_line=target[row.posting_line.source_line_id],
                subaccount=row.subaccount,
            )
            for row in CapitalAllocation.objects.filter(posting_line__posting=original).select_related(
                "posting_line"
            )
        ]
    )
    InvestmentMovement.objects.bulk_create(
        [
            InvestmentMovement(
                business=original.business,
                posting_line=target[row.posting_line.source_line_id],
                investment=row.investment,
                quantity=-row.quantity,
            )
            for row in InvestmentMovement.objects.filter(posting_line__posting=original).select_related(
                "posting_line"
            )
        ]
    )


def dimension_balance(business, kind: str, object_id: UUID, account_id: UUID, as_of: Any = None) -> Decimal:
    rows = PostingLine.objects.filter(
        business=business,
        posting__is_finalized=True,
        account_id=account_id,
        specialized_dimensions__kind=kind,
        specialized_dimensions__object_id=object_id,
    )
    if as_of:
        rows = rows.filter(posting__effective_date__lte=as_of)
    value = rows.aggregate(
        debit=Sum("debit_base", default=Decimal(0)), credit=Sum("credit_base", default=Decimal(0))
    )
    return value["debit"] - value["credit"]
