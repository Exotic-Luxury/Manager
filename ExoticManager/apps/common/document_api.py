import json
from datetime import date
from decimal import Decimal, localcontext
from hashlib import sha256
from typing import Any, cast
from uuid import UUID

from django.db import transaction
from django.db.models import Count, OuterRef, Prefetch, Q, QuerySet, Sum
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.bank_and_cash_accounts.models import BankAccount
from apps.businesses.access import lock_business
from apps.common.cash_services import post_cash, save_cash, save_locked_cash
from apps.common.catalog_api import TenantRelatedField, TenantViewSet
from apps.common.concurrency import IntegrityConflict, expected_version
from apps.common.document_models import DocumentStatus
from apps.common.document_selectors import (
    aggregate_subquery,
    order_lines,
    outstanding_orders,
    unconverted_quotes,
)
from apps.common.document_services import (
    DocumentSpec,
    active_allocations,
    active_applications,
    change_order,
    delete_document,
    invoice_totals,
    order_billed_quantity,
    order_field,
    post_invoice,
    reverse_document,
    save_commercial,
    save_locked_commercial,
)
from apps.common.filters import exact_value, validate_query
from apps.common.json_contract import StrictSerializer
from apps.common.models import DocumentCreateRequest
from apps.common.money import ExactDecimalField
from apps.common.note_services import post_note
from apps.credit_notes.models import CreditNote, CreditNoteApplication
from apps.currencies.models import BusinessCurrency
from apps.debit_notes.models import DebitNote, DebitNoteApplication
from apps.divisions.models import Division
from apps.inventory_items.models import InventoryItem
from apps.inventory_locations.models import InventoryLocation
from apps.journal_entries.api import ReversalInputSerializer
from apps.ledger.api import VERSION
from apps.ledger.models import Account, Posting
from apps.ledger.selectors import with_posting_ids
from apps.non_inventory_items.models import NonInventoryItem
from apps.payments.models import PaymentAllocation
from apps.projects.models import Project
from apps.receipts.models import ReceiptAllocation
from apps.sales_orders.models import SalesOrderLine
from apps.taxes.models import TaxCode
from apps.users.models import User

ZERO = Decimal(0)
IDEMPOTENCY = OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER, required=False)
LIST_PARAMETERS = [
    OpenApiParameter("reference", str, description="Referencia exacta y sensible a mayúsculas."),
    OpenApiParameter("status", str),
    OpenApiParameter("party_id", UUID),
    OpenApiParameter("date_from", date),
    OpenApiParameter("date_to", date),
]
QUOTE_PARAMETER = OpenApiParameter("quote_id", UUID)
SALES_ORDER_PARAMETER = OpenApiParameter("sales_order_id", UUID)
PURCHASE_ORDER_PARAMETER = OpenApiParameter("purchase_order_id", UUID)
WORKFLOW_PARAMETER = OpenApiParameter("workflow", str, description="open en órdenes o unconverted en cotizaciones")



def related(model: Any, source: str, *, required: bool = False) -> TenantRelatedField:
    return TenantRelatedField(
        queryset=model.objects.all(), source=source, allow_null=not required, required=required
    )


def decimal_amount(*, default: Any = None, write: bool = False, places: int = 8) -> serializers.DecimalField:
    kwargs: dict[str, Any] = {"max_digits": 24, "decimal_places": places}
    if default is not None:
        kwargs["default"] = default
    return ExactDecimalField(**kwargs) if write else serializers.DecimalField(**kwargs)


class DocumentInput(StrictSerializer):
    reference = serializers.CharField(max_length=255, allow_blank=True, default="", trim_whitespace=False)
    description = serializers.CharField(max_length=255, allow_blank=True, default="")
    document_date = serializers.DateField()
    currency_id = related(BusinessCurrency, "currency", required=True)
    division_id = related(Division, "division")


class CommercialLineInput(StrictSerializer):
    line_id = serializers.UUIDField(required=False, allow_null=True)
    project_id = related(Project, "project")
    inventory_item_id = related(InventoryItem, "inventory_item")
    non_inventory_item_id = related(NonInventoryItem, "non_inventory_item")
    account_id = related(Account, "account")
    tax_code_id = related(TaxCode, "tax_code")
    description = serializers.CharField(max_length=255, allow_blank=True, default="")
    quantity = decimal_amount(write=True, places=10)
    unit_price = decimal_amount(write=True, places=10)
    discount_percent = ExactDecimalField(max_digits=12, decimal_places=6, default=ZERO)
    discount_amount = decimal_amount(default=ZERO, write=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not {"quantity", "unit_price"} <= set(attrs):
            raise serializers.ValidationError("Cantidad y precio son obligatorios.")
        return attrs


class CommercialInput(DocumentInput):
    amount_includes_tax = serializers.BooleanField(default=False)
    withholding_percent = ExactDecimalField(max_digits=12, decimal_places=6, default=ZERO)
    withholding_amount = decimal_amount(default=ZERO, write=True)
    withholding_account_id = related(Account, "withholding_account")
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=CommercialLineInput(), max_length=200
    )


class InvoiceInput(CommercialInput):
    physical_location_id = related(InventoryLocation, "physical_location")
    due_date = serializers.DateField(allow_null=True, required=False)


class CashLineInput(StrictSerializer):
    line_id = serializers.UUIDField(required=False, allow_null=True)
    project_id = related(Project, "project")
    account_id = related(Account, "account", required=True)
    description = serializers.CharField(max_length=255, allow_blank=True, default="")
    amount = decimal_amount(write=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not {"account", "amount"} <= set(attrs):
            raise serializers.ValidationError("Cuenta e importe obligatorios.")
        return attrs


class AllocationInput(StrictSerializer):
    amount = decimal_amount(write=True)
    invoice_amount = decimal_amount(write=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not {"invoice", "amount", "invoice_amount"} <= set(attrs):
            raise serializers.ValidationError("Factura e importes de la asignación son obligatorios.")
        return attrs


class CashInput(DocumentInput):
    bank_account_id = related(BankAccount, "bank_account")
    advance_amount = decimal_amount(default=ZERO, write=True)
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(child=CashLineInput(), max_length=200)


class CommercialLineOutput(serializers.Serializer):
    project_id = serializers.UUIDField(allow_null=True)
    id = serializers.UUIDField()
    position = serializers.IntegerField()
    inventory_item_id = serializers.UUIDField(allow_null=True)
    non_inventory_item_id = serializers.UUIDField(allow_null=True)
    account_id = serializers.UUIDField(allow_null=True)
    tax_code_id = serializers.UUIDField(allow_null=True)
    tax_rate_id = serializers.UUIDField(allow_null=True)
    item_code = serializers.CharField(allow_blank=True)
    description = serializers.CharField(allow_blank=True)
    quantity = decimal_amount(places=10)
    unit_price = decimal_amount(places=10)
    discount_percent = serializers.DecimalField(max_digits=12, decimal_places=6)
    discount_amount = decimal_amount()
    subtotal = decimal_amount()
    tax_total = decimal_amount()
    total = decimal_amount()
    tax_detail = serializers.JSONField()


class DocumentOutput(serializers.Serializer):
    id = serializers.UUIDField()
    reference = serializers.CharField(allow_blank=True)
    description = serializers.CharField(allow_blank=True)
    document_date = serializers.DateField(allow_null=True)
    party_id = serializers.UUIDField(allow_null=True)
    party_name = serializers.CharField(allow_blank=True)
    party_tax_identifier = serializers.CharField(allow_blank=True)
    billing_address = serializers.CharField(allow_blank=True)
    currency_id = serializers.UUIDField(allow_null=True)
    currency_code = serializers.CharField(source="currency.currency_id", allow_null=True, default=None)
    division_id = serializers.UUIDField(allow_null=True)
    status = serializers.ChoiceField(choices=DocumentStatus.choices)
    version = serializers.IntegerField()
    total = decimal_amount()


class CommercialOutput(DocumentOutput):
    amount_includes_tax = serializers.BooleanField()
    withholding_percent = serializers.DecimalField(max_digits=12, decimal_places=6)
    withholding_amount = decimal_amount()
    withholding_total = decimal_amount()
    withholding_account_id = serializers.UUIDField(allow_null=True)
    subtotal = decimal_amount()
    tax_total = decimal_amount()
    lines = CommercialLineOutput(many=True)


class AccountingOutput(DocumentOutput):
    posted_at = serializers.DateTimeField(allow_null=True)
    control_account_id = serializers.UUIDField(allow_null=True)
    total_base = decimal_amount()
    exchange_rate = serializers.DecimalField(max_digits=24, decimal_places=12)
    posting_id = serializers.SerializerMethodField()
    reversal_id = serializers.SerializerMethodField()

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_posting_id(self, obj: Any) -> UUID | None:
        if hasattr(obj, "_posting_id"):
            return obj._posting_id
        return (
            Posting.objects.filter(source_id=obj.source_id, reversal_of__isnull=True)
            .values_list("id", flat=True)
            .first()
            if obj.source_id
            else None
        )

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_reversal_id(self, obj: Any) -> UUID | None:
        if hasattr(obj, "_reversal_id"):
            return obj._reversal_id
        return (
            Posting.objects.filter(source_id=obj.source_id, reversal_of__isnull=False)
            .values_list("id", flat=True)
            .first()
            if obj.source_id
            else None
        )


class InvoiceOutput(AccountingOutput):
    physical_location_id = serializers.UUIDField(allow_null=True)
    physical_document_id = serializers.UUIDField(source="physical_document.id", allow_null=True, default=None)
    amount_includes_tax = serializers.BooleanField()
    withholding_percent = serializers.DecimalField(max_digits=12, decimal_places=6)
    withholding_amount = decimal_amount()
    withholding_total = decimal_amount()
    withholding_account_id = serializers.UUIDField(allow_null=True)
    subtotal = decimal_amount()
    tax_total = decimal_amount()
    due_date = serializers.DateField(allow_null=True)
    lines = CommercialLineOutput(many=True)
    allocated = serializers.SerializerMethodField()
    late_fee_amount = serializers.SerializerMethodField()
    outstanding = serializers.SerializerMethodField()
    outstanding_base = serializers.SerializerMethodField()
    payment_status = serializers.SerializerMethodField()

    def balances(self, obj: Any) -> tuple[Decimal, Decimal]:
        if not hasattr(obj, "_allocated"):
            if obj.status != DocumentStatus.POSTED:
                obj._allocated = (ZERO, ZERO)
            elif hasattr(obj, "_allocation_amount"):
                obj._allocated = (obj._allocation_amount, obj._allocation_base)
            else:
                obj._allocated = active_allocations(obj)
        return obj._allocated

    @extend_schema_field(serializers.CharField())
    def get_allocated(self, obj: Any) -> str:
        return format(self.balances(obj)[0], "f")

    def totals(self, obj: Any) -> tuple[Decimal, Decimal]:
        if not hasattr(obj, "_invoice_totals"):
            obj._invoice_totals = invoice_totals(obj)
        return obj._invoice_totals

    @extend_schema_field(serializers.CharField())
    def get_late_fee_amount(self, obj:Any) -> str:
        return format(self.totals(obj)[0]-obj.total,"f")

    @extend_schema_field(serializers.CharField())
    def get_outstanding(self, obj: Any) -> str:
        return format(self.totals(obj)[0] - self.balances(obj)[0] if obj.status == DocumentStatus.POSTED else ZERO, "f")

    @extend_schema_field(serializers.CharField())
    def get_outstanding_base(self, obj: Any) -> str:
        return format(
            self.totals(obj)[1] - self.balances(obj)[1] if obj.status == DocumentStatus.POSTED else ZERO, "f"
        )

    @extend_schema_field(serializers.CharField())
    def get_payment_status(self, obj: Any) -> str:
        if obj.status != DocumentStatus.POSTED:
            return obj.status
        paid, _ = self.balances(obj)
        return "paid" if paid == self.totals(obj)[0] else "partial" if paid else "unpaid"


class OrderLineOutput(CommercialLineOutput):
    def billed(self, obj: Any) -> Decimal:
        if not hasattr(obj, "_billed_qty"):
            obj._billed_qty = order_billed_quantity(obj.pk, sale=isinstance(obj, SalesOrderLine))
        return obj._billed_qty

    billed_quantity = serializers.SerializerMethodField()
    remaining_quantity = serializers.SerializerMethodField()
    remaining_discount_amount = serializers.SerializerMethodField()
    fulfilled_quantity = serializers.SerializerMethodField()
    pending_fulfillment_quantity = serializers.SerializerMethodField()

    def fulfilled(self, obj: Any) -> Decimal:
        if not hasattr(obj, "_fulfilled_qty"):
            obj._fulfilled_qty = obj.stock_lines.filter(document__status=DocumentStatus.POSTED).aggregate(
                total=Sum("quantity", default=ZERO))["total"]
        return obj._fulfilled_qty

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_fulfilled_quantity(self, obj: Any) -> str | None:
        return format(self.fulfilled(obj), "f") if obj.inventory_item_id else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_pending_fulfillment_quantity(self, obj: Any) -> str | None:
        return format(obj.quantity - self.fulfilled(obj), "f") if obj.inventory_item_id else None

    @extend_schema_field(serializers.CharField())
    def get_billed_quantity(self, obj: Any) -> str:
        return format(self.billed(obj), "f")

    @extend_schema_field(serializers.CharField())
    def get_remaining_quantity(self, obj: Any) -> str:
        return format(obj.quantity - self.billed(obj), "f")

    @extend_schema_field(serializers.CharField())
    def get_remaining_discount_amount(self, obj: Any) -> str:
        from apps.common.money import quantize_amount

        remaining = obj.quantity - self.billed(obj)
        with localcontext() as ctx:
            ctx.prec = 64
            return str(
                quantize_amount(
                    obj.discount_amount * remaining / obj.quantity,
                    obj.document.currency.currency.decimal_places,
                )
            )


class PreInvoiceOutput(CommercialOutput):
    expected_date = serializers.DateField(allow_null=True)


class QuoteOutput(PreInvoiceOutput):
    linked_orders = serializers.SerializerMethodField()
    linked_invoices = serializers.SerializerMethodField()

    def get_linked_orders(self, obj: Any) -> int:
        if hasattr(obj, "_linked_orders"):
            return obj._linked_orders
        return obj.orders.filter(status__in=[DocumentStatus.DRAFT, DocumentStatus.ISSUED]).count()

    def get_linked_invoices(self, obj: Any) -> int:
        if hasattr(obj, "_linked_invoices"):
            return obj._linked_invoices
        return obj.invoices.filter(status__in=[DocumentStatus.DRAFT, DocumentStatus.POSTED]).count()


class OrderOutput(PreInvoiceOutput):
    quote_id = serializers.UUIDField(allow_null=True)
    lines = OrderLineOutput(many=True)
    billing_status = serializers.SerializerMethodField()

    @extend_schema_field(serializers.CharField())
    def get_billing_status(self, obj: Any) -> str:
        if obj.status != DocumentStatus.ISSUED:
            return obj.status
        billed = [OrderLineOutput().billed(line) for line in obj.lines.all()]
        quantities = [line.quantity for line in obj.lines.all()]
        return "billed" if billed == quantities else "partial" if any(billed) else "pending"


class CashLineOutput(serializers.Serializer):
    project_id = serializers.UUIDField(allow_null=True)
    id = serializers.UUIDField()
    position = serializers.IntegerField()
    account_id = serializers.UUIDField()
    description = serializers.CharField(allow_blank=True)
    amount = decimal_amount()


class AllocationOutput(serializers.Serializer):
    id = serializers.UUIDField()
    invoice_id = serializers.UUIDField()
    invoice_reference = serializers.CharField(source="invoice.reference")
    invoice_currency_code = serializers.CharField(source="invoice.currency.currency_id")
    amount = decimal_amount()
    invoice_amount = decimal_amount()
    base_amount = decimal_amount()


class CashOutput(AccountingOutput):
    bank_account_id = serializers.UUIDField(allow_null=True)
    bank_account_name = serializers.CharField(source="bank_account.name", allow_null=True, default=None)
    advance_from_id = serializers.UUIDField(allow_null=True)
    advance_amount = decimal_amount()
    advance_base = decimal_amount()
    applied_base = decimal_amount()
    exchange_difference_account_id = serializers.UUIDField(allow_null=True)
    exchange_difference_base = decimal_amount()
    available_advance = serializers.SerializerMethodField()
    lines = CashLineOutput(many=True)
    allocations = AllocationOutput(many=True)

    @extend_schema_field(serializers.CharField())
    def get_available_advance(self, obj: Any) -> str:
        if obj.status != DocumentStatus.POSTED or not obj.advance_amount:
            return "0"
        applied = obj._applied_amount if hasattr(obj, "_applied_amount") else active_applications(obj)[0]
        return format(obj.advance_amount - applied, "f")


class DocumentViewSet(TenantViewSet, viewsets.ModelViewSet):
    spec: DocumentSpec
    input_class: type[StrictSerializer]

    def get_queryset(self) -> QuerySet:
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False) or self.action != "list":
            return queryset
        allowed = {"reference", "status", "party_id", "date_from", "date_to", "page", "page_size"}
        if self.spec.note:
            allowed.add("invoice_id")
        elif self.spec.allocation_model is None:
            if not self.spec.quote:
                allowed.add("quote_id")
            if not self.spec.order:
                allowed.add(order_field(self.spec) + "_id")
            if self.spec.order:
                allowed.add("workflow")
        validate_query(self.request, allowed)
        params = self.request.query_params
        for field in ("quote_id", "sales_order_id", "purchase_order_id", "invoice_id"):
            if field in params:
                queryset = queryset.filter(**{field: serializers.UUIDField().run_validation(params[field])})
        if "workflow" in params:
            expected = "unconverted" if self.spec.quote else "open"
            if params["workflow"] != expected:
                raise serializers.ValidationError({"workflow": "Filtro de flujo no permitido."})
            queryset = unconverted_quotes(queryset) if self.spec.quote else outstanding_orders(queryset, self.spec)
        if "reference" in params:
            queryset = queryset.filter(reference__exact=exact_value(self.request, "reference"))
        if "status" in params:
            value = serializers.ChoiceField(choices=DocumentStatus.choices).run_validation(params["status"])
            queryset = queryset.filter(status=value)
        if "party_id" in params:
            queryset = queryset.filter(party_id=serializers.UUIDField().run_validation(params["party_id"]))
        for field, comparison in (("date_from", "gte"), ("date_to", "lte")):
            if field in params:
                queryset = queryset.filter(
                    **{f"document_date__{comparison}": serializers.DateField().run_validation(params[field])}
                )
        return queryset

    def output(self, document: Any, *, created: bool = False) -> Response:
        return Response(
            self.get_serializer(document).data,
            status=201 if created else 200,
            headers={"ETag": f'"{document.version}"'},
        )

    def save_document(self, *, business_locked: bool = False, **kwargs: Any) -> Any:
        if self.spec.allocation_model is not None:
            service = save_locked_cash if business_locked else save_cash
        else:
            service = save_locked_commercial if business_locked else save_commercial
        return service(spec=self.spec, **kwargs)

    @transaction.atomic
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        actor = cast(User, request.user)
        business = lock_business(actor, self.business(write=True), self.resource)
        key = request.headers.get("Idempotency-Key")
        request_hash = sha256(
            json.dumps(request.data, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        if key is not None:
            if not key.strip() or len(key) > 128:
                raise serializers.ValidationError("Idempotency-Key inválida.")
            old = DocumentCreateRequest.objects.filter(
                business=business, actor=actor, resource=self.resource, key=key
            ).first()
            if old:
                if old.request_hash != request_hash:
                    raise IntegrityConflict("La clave de idempotencia fue utilizada con otra solicitud.")
                return Response(old.response, status=201, headers={"ETag": f'"{old.response["version"]}"'})
        serializer = self.input_class(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        document = self.save_document(
            business_locked=True, business=business, actor=actor, data=dict(serializer.validated_data),
        )
        response = self.output(document, created=True)
        if key is not None:
            DocumentCreateRequest.objects.create(
                business=business,
                actor=actor,
                resource=self.resource,
                key=key,
                request_hash=request_hash,
                response=response.data,
            )
        return response

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.output(self.get_object())

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.business(write=True)
        serializer = self.input_class(
            data=request.data, partial=kwargs.get("partial", False), context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        return self.output(
            self.save_document(
                business=business,
                actor=cast(User, request.user),
                key=self.kwargs["pk"],
                version=expected_version(request),
                data=dict(serializer.validated_data),
            )
        )

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        delete_document(
            spec=self.spec,
            business=self.business(write=True),
            actor=cast(User, request.user),
            key=self.kwargs["pk"],
            version=expected_version(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class AccountingViewSet(DocumentViewSet):
    def get_queryset(self) -> QuerySet:
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False) or self.action not in ("list", "retrieve"):
            return queryset
        queryset = with_posting_ids(queryset.order_by("reference", "id"))
        if self.spec.allocation_model is not None:
            applications = self.spec.model._default_manager.filter(advance_from_id=OuterRef("pk"), status=DocumentStatus.POSTED)
            return queryset.annotate(
                _applied_amount=aggregate_subquery(applications, "advance_from_id", "total"),
            )
        if self.spec.note:
            return queryset
        if self.spec.sale:
            from apps.late_payment_fees.models import LatePaymentFee
            fees = LatePaymentFee.objects.filter(invoice_id=OuterRef("pk"), status=DocumentStatus.POSTED)
            queryset = queryset.annotate(
                _fee_amount=aggregate_subquery(fees, "invoice_id", "amount"),
                _fee_base=aggregate_subquery(fees, "invoice_id", "total_base"),
            )
        allocation_model = ReceiptAllocation if self.spec.sale else PaymentAllocation
        allocations = allocation_model.objects.filter(invoice_id=OuterRef("pk"), document__status=DocumentStatus.POSTED)
        model = CreditNote if self.spec.sale else DebitNote
        notes = model.objects.filter(invoice_id=OuterRef("pk"), status=DocumentStatus.POSTED)
        application_model = CreditNoteApplication if self.spec.sale else DebitNoteApplication
        applications = application_model.objects.filter(invoice_id=OuterRef("pk"), reversal_date__isnull=True)
        return queryset.annotate(
            _allocation_amount=aggregate_subquery(allocations, "invoice_id", "invoice_amount")
            + aggregate_subquery(notes, "invoice_id", "applied_amount")
            + aggregate_subquery(applications, "invoice_id", "settlement_amount"),
            _allocation_base=aggregate_subquery(allocations, "invoice_id", "base_amount")
            + aggregate_subquery(notes, "invoice_id", "applied_base")
            + aggregate_subquery(applications, "invoice_id", "settlement_base"),
        )

    @extend_schema(request=None, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def post(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        service = post_note if self.spec.note else post_cash if self.spec.allocation_model is not None else post_invoice
        return self.output(
            service(
                spec=self.spec,
                business=self.business(write=True),
                actor=cast(User, request.user),
                key=pk,
                version=expected_version(request),
            )
        )

    @extend_schema(request=ReversalInputSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def reverse(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        serializer = ReversalInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.output(
            reverse_document(
                spec=self.spec,
                business=self.business(write=True),
                actor=cast(User, request.user),
                key=pk,
                version=expected_version(request),
                **serializer.validated_data,
            )
        )


class OrderViewSet(DocumentViewSet):
    def get_queryset(self) -> QuerySet:
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return queryset
        if self.spec.quote:
            return queryset.order_by("reference", "id").annotate(
                _linked_orders=Count("orders", filter=Q(orders__status__in=[DocumentStatus.DRAFT, DocumentStatus.ISSUED]), distinct=True),
                _linked_invoices=Count("invoices", filter=Q(invoices__status__in=[DocumentStatus.DRAFT, DocumentStatus.POSTED]), distinct=True),
            )
        return queryset.prefetch_related(None).prefetch_related(Prefetch("lines", queryset=order_lines(self.spec)))

    @extend_schema(request=None, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def issue(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        return self.output(
            change_order(
                spec=self.spec,
                business=self.business(write=True),
                actor=cast(User, request.user),
                key=pk,
                version=expected_version(request),
            )
        )

    @extend_schema(request=None, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def cancel(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        return self.output(
            change_order(
                spec=self.spec,
                business=self.business(write=True),
                actor=cast(User, request.user),
                key=pk,
                version=expected_version(request),
                cancel=True,
            )
        )
