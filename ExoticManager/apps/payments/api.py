from typing import Any

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.cash_services import PAYMENT
from apps.common.document_api import (
    IDEMPOTENCY,
    LIST_PARAMETERS,
    AccountingViewSet,
    AllocationInput,
    CashInput,
    CashOutput,
    related,
)
from apps.ledger.api import VERSION
from apps.payments.models import Payment
from apps.purchase_invoices.models import PurchaseInvoice
from apps.suppliers.models import Supplier


class PaymentAllocationInput(AllocationInput):
    invoice_id = related(PurchaseInvoice, "invoice", required=True)


class PaymentInput(CashInput):
    party_id = related(Supplier, "party")
    advance_from_id = related(Payment, "advance_from")
    allocations: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=PaymentAllocationInput(), max_length=200
    )


class PaymentSerializer(CashOutput):
    pass


@extend_schema_view(
    list=extend_schema(parameters=LIST_PARAMETERS),
    create=extend_schema(request=PaymentInput, responses={201: PaymentSerializer}, parameters=[IDEMPOTENCY]),
    update=extend_schema(request=PaymentInput, parameters=[VERSION]),
    partial_update=extend_schema(request=PaymentInput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
)
class PaymentViewSet(AccountingViewSet):
    queryset = Payment.objects.select_related("currency", "party", "bank_account").prefetch_related(
        "lines", "allocations__invoice__currency"
    )
    serializer_class = PaymentSerializer
    input_class = PaymentInput
    resource = "payments"
    spec = PAYMENT
