from typing import Any

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.document_api import IDEMPOTENCY, LIST_PARAMETERS, CommercialLineInput, related
from apps.common.document_services import DEBIT_NOTE
from apps.common.note_api import (
    NoteApplicationInput,
    NoteApplicationOutput,
    NoteInput,
    NoteOutput,
    NoteViewSet,
)
from apps.debit_notes.models import DebitNote
from apps.ledger.api import VERSION
from apps.purchase_invoices.models import PurchaseInvoice, PurchaseInvoiceLine
from apps.suppliers.models import Supplier


class DebitNoteLineInput(CommercialLineInput):
    return_invoice_line_id = related(PurchaseInvoiceLine, "return_invoice_line")


class DebitNoteInput(NoteInput):
    party_id = related(Supplier, "party", required=True)
    invoice_id = related(PurchaseInvoice, "invoice")
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(child=DebitNoteLineInput(), max_length=200)


class DebitNoteApplicationInput(NoteApplicationInput):
    invoice_id = related(PurchaseInvoice, "invoice")


class DebitNoteSerializer(NoteOutput):
    pass


@extend_schema_view(
    list=extend_schema(parameters=[*LIST_PARAMETERS, OpenApiParameter("invoice_id", str)]),
    create=extend_schema(
        request=DebitNoteInput, responses={201: DebitNoteSerializer}, parameters=[IDEMPOTENCY]
    ),
    update=extend_schema(request=DebitNoteInput, parameters=[VERSION]),
    partial_update=extend_schema(request=DebitNoteInput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
    apply_credit=extend_schema(
        request=DebitNoteApplicationInput, responses={201: NoteApplicationOutput}, parameters=[VERSION]
    ),
)
class DebitNoteViewSet(NoteViewSet):
    queryset = DebitNote.objects.select_related("party", "currency", "invoice").prefetch_related("lines")
    serializer_class = DebitNoteSerializer
    input_class = DebitNoteInput
    application_input = DebitNoteApplicationInput
    resource = "debit_notes"
    spec = DEBIT_NOTE
