from uuid import UUID

from django.db.models import OuterRef, QuerySet, Subquery

from apps.ledger.models import AccountingSource, Posting, SourceKind


def resource_document_id(source: AccountingSource) -> UUID:
    if source.kind == SourceKind.CREDIT_NOTE_APPLICATION:
        from apps.credit_notes.models import CreditNoteApplication

        return CreditNoteApplication.objects.values_list("note_id", flat=True).get(pk=source.document_id)
    if source.kind == SourceKind.DEBIT_NOTE_APPLICATION:
        from apps.debit_notes.models import DebitNoteApplication

        return DebitNoteApplication.objects.values_list("note_id", flat=True).get(pk=source.document_id)
    if source.kind == SourceKind.INVENTORY_ADJUSTMENT:
        from apps.inventory_items.models import InventoryValueAdjustment

        return InventoryValueAdjustment.objects.values_list("inventory_item_id", flat=True).get(pk=source.document_id)
    return source.document_id

def with_posting_ids(queryset: QuerySet, *, finalized_original: bool = False) -> QuerySet:
    """Load the original and reversal identifiers in the document query."""
    postings = Posting.objects.filter(source_id=OuterRef("source_id"))
    original = postings.filter(reversal_of__isnull=True)
    if finalized_original:
        original = original.filter(is_finalized=True)
    return queryset.annotate(
        _posting_id=Subquery(original.values("id")[:1]),
        _reversal_id=Subquery(postings.filter(reversal_of__isnull=False).values("id")[:1]),
    )
