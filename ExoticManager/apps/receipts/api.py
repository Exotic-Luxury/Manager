from typing import Any

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.cash_services import RECEIPT
from apps.common.document_api import (
    IDEMPOTENCY,
    LIST_PARAMETERS,
    AccountingViewSet,
    AllocationInput,
    CashInput,
    CashOutput,
    related,
)
from apps.customers.models import Customer
from apps.ledger.api import VERSION
from apps.receipts.models import Receipt
from apps.sales_invoices.models import SalesInvoice


class ReceiptAllocationInput(AllocationInput):
    invoice_id = related(SalesInvoice, "invoice", required=True)


class ReceiptInput(CashInput):
    party_id = related(Customer, "party")
    advance_from_id = related(Receipt, "advance_from")
    allocations: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=ReceiptAllocationInput(), max_length=200
    )


class ReceiptSerializer(CashOutput):
    pass


@extend_schema_view(
    list=extend_schema(parameters=LIST_PARAMETERS),
    create=extend_schema(request=ReceiptInput, responses={201: ReceiptSerializer}, parameters=[IDEMPOTENCY]),
    update=extend_schema(request=ReceiptInput, parameters=[VERSION]),
    partial_update=extend_schema(request=ReceiptInput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
)
class ReceiptViewSet(AccountingViewSet):
    queryset = Receipt.objects.select_related("currency", "party", "bank_account").prefetch_related(
        "lines", "allocations__invoice__currency"
    )
    serializer_class = ReceiptSerializer
    input_class = ReceiptInput
    resource = "receipts"
    spec = RECEIPT
