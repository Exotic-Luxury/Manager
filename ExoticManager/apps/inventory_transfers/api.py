from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.document_api import related
from apps.common.stock_api import StockInput, StockOutput, StockViewSet
from apps.common.stock_services import TRANSFER
from apps.inventory_locations.models import InventoryLocation
from apps.inventory_transfers.models import InventoryTransfer


class InventoryTransferInput(StockInput):
    destination_id = related(InventoryLocation, "destination", required=True)


class InventoryTransferOutput(StockOutput):
    destination_id = serializers.UUIDField()
    destination_name = serializers.CharField(source="destination.name")


@extend_schema_view(
    list=extend_schema(parameters=[OpenApiParameter("reference", str), OpenApiParameter("status", str)]),
    create=extend_schema(request=InventoryTransferInput, responses={201: InventoryTransferOutput}),
    update=extend_schema(request=InventoryTransferInput, responses=InventoryTransferOutput,
                         parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)]),
    destroy=extend_schema(parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)]),
)
class InventoryTransferViewSet(StockViewSet):
    resource = "inventory_transfers"
    spec = TRANSFER
    queryset = InventoryTransfer.objects.select_related("location", "destination")
    input_class = InventoryTransferInput
    serializer_class = InventoryTransferOutput
