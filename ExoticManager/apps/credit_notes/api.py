from typing import Any

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.document_api import IDEMPOTENCY, LIST_PARAMETERS, CommercialLineInput, related
from apps.common.document_services import CREDIT_NOTE
from apps.common.note_api import (
    NoteApplicationInput,
    NoteApplicationOutput,
    NoteInput,
    NoteOutput,
    NoteViewSet,
)
from apps.credit_notes.models import CreditNote
from apps.customers.models import Customer
from apps.ledger.api import VERSION
from apps.sales_invoices.models import SalesInvoice, SalesInvoiceLine


class CreditNoteLineInput(CommercialLineInput):
    return_invoice_line_id = related(SalesInvoiceLine, "return_invoice_line")


class CreditNoteInput(NoteInput):
    party_id = related(Customer, "party", required=True)
    invoice_id = related(SalesInvoice, "invoice")
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(child=CreditNoteLineInput(), max_length=200)


class CreditNoteApplicationInput(NoteApplicationInput):
    invoice_id = related(SalesInvoice, "invoice")


class CreditNoteSerializer(NoteOutput):
    pass


@extend_schema_view(
    list=extend_schema(parameters=[*LIST_PARAMETERS, OpenApiParameter("invoice_id", str)]),
    create=extend_schema(
        request=CreditNoteInput, responses={201: CreditNoteSerializer}, parameters=[IDEMPOTENCY]
    ),
    update=extend_schema(request=CreditNoteInput, parameters=[VERSION]),
    partial_update=extend_schema(request=CreditNoteInput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
    apply_credit=extend_schema(
        request=CreditNoteApplicationInput, responses={201: NoteApplicationOutput}, parameters=[VERSION]
    ),
)
class CreditNoteViewSet(NoteViewSet):
    queryset = CreditNote.objects.select_related("party", "currency", "invoice").prefetch_related("lines")
    serializer_class = CreditNoteSerializer
    input_class = CreditNoteInput
    application_input = CreditNoteApplicationInput
    resource = "credit_notes"
    spec = CREDIT_NOTE
