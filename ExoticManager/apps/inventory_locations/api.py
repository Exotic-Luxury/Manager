from django.db.models import Sum
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field, extend_schema_view
from rest_framework import serializers
from rest_framework.decorators import action

from apps.businesses.access import module_access
from apps.common.catalog_api import CatalogViewSet
from apps.common.filters import exact_value, validate_query
from apps.common.json_contract import StrictModelSerializer
from apps.inventory_items.models import StockMovement
from apps.inventory_locations.models import InventoryLocation


class InventoryLocationSerializer(StrictModelSerializer):
    code = serializers.CharField(max_length=32, trim_whitespace=False)

    class Meta:
        model = InventoryLocation
        fields = ["id", "code", "name", "is_active", "version"]
        read_only_fields = ["id", "version"]


class StockBalanceSerializer(serializers.Serializer):
    inventory_item_id = serializers.UUIDField()
    item_code = serializers.CharField(source="inventory_item__item_code")
    item_name = serializers.CharField(source="inventory_item__name")
    unit_name = serializers.CharField(source="inventory_item__unit_name")
    quantity = serializers.DecimalField(max_digits=None, decimal_places=10)


class StockMovementSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    effective_date = serializers.DateField()
    item_code = serializers.CharField(source="inventory_item.item_code")
    item_name = serializers.CharField(source="inventory_item.name")
    quantity = serializers.DecimalField(max_digits=24, decimal_places=10)
    is_reversal = serializers.SerializerMethodField()
    resource = serializers.SerializerMethodField()
    document_id = serializers.SerializerMethodField()
    reference = serializers.SerializerMethodField()

    def document_source(self, obj):
        if obj.receipt_line_id:
            return "goods_receipts", obj.receipt_line.document
        if obj.delivery_line_id:
            return "delivery_notes", obj.delivery_line.document
        if obj.credit_note_line_id:
            return "credit_notes", obj.credit_note_line.document
        if obj.debit_note_line_id:
            return "debit_notes", obj.debit_note_line.document
        if obj.opening_location_id:
            return "opening_balances", obj.opening_location.opening_item.opening_balance
        if obj.production_line_id:
            return "production_orders", obj.production_line.document
        if obj.write_off_line_id:
            return "inventory_write_offs", obj.write_off_line.document
        return "inventory_transfers", obj.transfer_line.document

    @extend_schema_field(serializers.BooleanField())
    def get_is_reversal(self, obj):
        return obj.reversal_of_id is not None

    @extend_schema_field(serializers.CharField())
    def get_resource(self, obj):
        return self.document_source(obj)[0]

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_document_id(self, obj):
        resource, doc = self.document_source(obj)
        return str(doc.pk) if resource in self.context["allowed"] else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_reference(self, obj):
        resource, doc = self.document_source(obj)
        return doc.reference if resource in self.context["allowed"] else None


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class InventoryLocationViewSet(CatalogViewSet):
    queryset = InventoryLocation.objects.all()
    serializer_class = InventoryLocationSerializer
    resource = "inventory_locations"
    exact_fields = ("code",)

    @extend_schema(responses=StockBalanceSerializer(many=True), parameters=[
        OpenApiParameter("item_code", str), OpenApiParameter("as_of", str),
    ])
    @action(detail=True, methods=["get"])
    def stock(self, request, **kwargs):
        location = self.get_object()
        validate_query(request, {"page", "page_size", "item_code", "as_of"})
        day = serializers.DateField().run_validation(request.query_params["as_of"]) if "as_of" in request.query_params else timezone.localdate()
        query = StockMovement.objects.filter(business=location.business, location=location, effective_date__lte=day)
        if "item_code" in request.query_params:
            query = query.filter(inventory_item__item_code__exact=exact_value(request, "item_code"))
        rows = query.values("inventory_item_id", "inventory_item__item_code", "inventory_item__name",
                            "inventory_item__unit_name").annotate(quantity=Sum("quantity")).exclude(
            quantity=0).order_by("inventory_item__item_code", "inventory_item_id")
        page = self.paginate_queryset(rows)
        return self.get_paginated_response(StockBalanceSerializer(page, many=True).data)


    @extend_schema(responses=StockMovementSerializer(many=True), parameters=[
        OpenApiParameter("item_code", str), OpenApiParameter("as_of", str),
    ])
    @action(detail=True, methods=["get"])
    def movements(self, request, **kwargs):
        location = self.get_object()
        validate_query(request, {"page", "page_size", "item_code", "as_of"})
        day = serializers.DateField().run_validation(request.query_params["as_of"]) if "as_of" in request.query_params else timezone.localdate()
        rows = StockMovement.objects.filter(business=location.business, location=location, effective_date__lte=day)
        if "item_code" in request.query_params:
            rows = rows.filter(inventory_item__item_code__exact=exact_value(request, "item_code"))
        rows = rows.select_related("inventory_item", "receipt_line__document", "delivery_line__document",
                                   "transfer_line__document", "write_off_line__document", "credit_note_line__document", "debit_note_line__document", "production_line__document", "opening_location__opening_item__opening_balance").order_by("-effective_date", "-created_at", "id")
        page = self.paginate_queryset(rows)
        allowed = {grant.code for grant in module_access(request.user, location.business)}
        return self.get_paginated_response(StockMovementSerializer(page, many=True, context={"allowed": allowed}).data)
