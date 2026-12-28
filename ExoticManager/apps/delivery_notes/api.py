from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.common.document_api import related
from apps.common.stock_api import StockInput, StockLineInput, StockLineOutput, StockOutput, StockViewSet
from apps.common.stock_invoice_links_api import InvoiceLinkViewSet, LinkSerializerBase
from apps.common.stock_services import DELIVERY
from apps.customers.models import Customer
from apps.delivery_notes.models import DeliveryNote, DeliveryNoteInvoiceLink
from apps.sales_invoices.models import SalesInvoice
from apps.sales_orders.models import SalesOrder, SalesOrderLine


class DeliveryNoteLineInput(StockLineInput):
    order_line_id = related(SalesOrderLine, "order_line")


class DeliveryNoteInput(StockInput):
    party_id = related(Customer, "party", required=True)
    order_id = related(SalesOrder, "order")
    lines: serializers.ListSerializer = serializers.ListSerializer(child=DeliveryNoteLineInput(), max_length=250, allow_empty=False)


class DeliveryNoteLineOutput(StockLineOutput):
    invoice_line_id = serializers.UUIDField(allow_null=True)
    order_line_id = serializers.UUIDField(allow_null=True)


class DeliveryNoteOutput(StockOutput):
    invoice_id = serializers.UUIDField(allow_null=True)
    party_id = serializers.UUIDField()
    party_name = serializers.CharField(source="party.name")
    order_id = serializers.UUIDField(allow_null=True)
    lines = DeliveryNoteLineOutput(many=True)


@extend_schema_view(
    list=extend_schema(parameters=[OpenApiParameter("reference", str), OpenApiParameter("status", str) , OpenApiParameter('order_id', str)]),
    create=extend_schema(request=DeliveryNoteInput, responses={201: DeliveryNoteOutput}),
    update=extend_schema(request=DeliveryNoteInput, responses=DeliveryNoteOutput,
                         parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)]),
    destroy=extend_schema(parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)]),
)
class DeliveryNoteViewSet(StockViewSet):
    resource = "delivery_notes"
    spec = DELIVERY
    queryset = DeliveryNote.objects.select_related("location", "party")
    input_class = DeliveryNoteInput
    serializer_class = DeliveryNoteOutput


class DeliveryNoteInvoiceLinkSerializer(LinkSerializerBase):
    document_id = TenantRelatedField(source="document", queryset=DeliveryNote.objects.all())
    invoice_id = TenantRelatedField(source="invoice", queryset=SalesInvoice.objects.all())

    class Meta(LinkSerializerBase.Meta):
        model = DeliveryNoteInvoiceLink


class DeliveryNoteInvoiceLinkViewSet(InvoiceLinkViewSet):
    queryset = DeliveryNoteInvoiceLink.objects.select_related("document", "invoice")
    serializer_class = DeliveryNoteInvoiceLinkSerializer
    resource = "delivery_notes"
    invoice_resource = "sales_invoices"
