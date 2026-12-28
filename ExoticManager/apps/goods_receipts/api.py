from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.common.document_api import related
from apps.common.stock_api import StockInput, StockLineInput, StockLineOutput, StockOutput, StockViewSet
from apps.common.stock_invoice_links_api import InvoiceLinkViewSet, LinkSerializerBase
from apps.common.stock_services import RECEIPT
from apps.goods_receipts.models import GoodsReceipt, GoodsReceiptInvoiceLink
from apps.purchase_invoices.models import PurchaseInvoice
from apps.purchase_orders.models import PurchaseOrder, PurchaseOrderLine
from apps.suppliers.models import Supplier


class GoodsReceiptLineInput(StockLineInput):
    order_line_id = related(PurchaseOrderLine, "order_line")


class GoodsReceiptInput(StockInput):
    party_id = related(Supplier, "party", required=True)
    order_id = related(PurchaseOrder, "order")
    lines: serializers.ListSerializer = serializers.ListSerializer(child=GoodsReceiptLineInput(), max_length=250, allow_empty=False)


class GoodsReceiptLineOutput(StockLineOutput):
    invoice_line_id = serializers.UUIDField(allow_null=True)
    order_line_id = serializers.UUIDField(allow_null=True)


class GoodsReceiptOutput(StockOutput):
    invoice_id = serializers.UUIDField(allow_null=True)
    party_id = serializers.UUIDField()
    party_name = serializers.CharField(source="party.name")
    order_id = serializers.UUIDField(allow_null=True)
    lines = GoodsReceiptLineOutput(many=True)


@extend_schema_view(
    list=extend_schema(parameters=[OpenApiParameter("reference", str), OpenApiParameter("status", str) , OpenApiParameter('order_id', str)]),
    create=extend_schema(request=GoodsReceiptInput, responses={201: GoodsReceiptOutput}),
    update=extend_schema(request=GoodsReceiptInput, responses=GoodsReceiptOutput,
                         parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)]),
    destroy=extend_schema(parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)]),
)
class GoodsReceiptViewSet(StockViewSet):
    resource = "goods_receipts"
    spec = RECEIPT
    queryset = GoodsReceipt.objects.select_related("location", "party")
    input_class = GoodsReceiptInput
    serializer_class = GoodsReceiptOutput


class GoodsReceiptInvoiceLinkSerializer(LinkSerializerBase):
    document_id = TenantRelatedField(source="document", queryset=GoodsReceipt.objects.all())
    invoice_id = TenantRelatedField(source="invoice", queryset=PurchaseInvoice.objects.all())

    class Meta(LinkSerializerBase.Meta):
        model = GoodsReceiptInvoiceLink


class GoodsReceiptInvoiceLinkViewSet(InvoiceLinkViewSet):
    queryset = GoodsReceiptInvoiceLink.objects.select_related("document", "invoice")
    serializer_class = GoodsReceiptInvoiceLinkSerializer
    resource = "goods_receipts"
    invoice_resource = "purchase_invoices"
