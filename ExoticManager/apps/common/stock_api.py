from typing import Any, cast

from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.businesses.access import require_module
from apps.businesses.models import Business
from apps.common.catalog_api import TenantViewSet
from apps.common.concurrency import expected_version
from apps.common.document_api import related
from apps.common.filters import exact_value, validate_query
from apps.common.json_contract import StrictSerializer
from apps.common.money import ExactDecimalField
from apps.common.stock_services import StockSpec, confirm_stock, delete_stock, save_stock
from apps.inventory_items.models import InventoryItem
from apps.inventory_locations.models import InventoryLocation
from apps.users.models import User


class StockLineInput(StrictSerializer):
    line_id = serializers.UUIDField(required=False, allow_null=True)
    inventory_item_id = related(InventoryItem, "inventory_item", required=True)
    quantity = ExactDecimalField(max_digits=24, decimal_places=10)
    description = serializers.CharField(max_length=255, allow_blank=True, default="")


class StockInput(StrictSerializer):
    reference = serializers.CharField(max_length=255, trim_whitespace=False)
    description = serializers.CharField(max_length=255, allow_blank=True, default="")
    document_date = serializers.DateField()
    location_id = related(InventoryLocation, "location", required=True)
    lines: serializers.ListSerializer = serializers.ListSerializer(child=StockLineInput(), max_length=250, allow_empty=False)

    def validate_reference(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("Ingrese una referencia.")
        return value


class StockLineOutput(serializers.Serializer):
    id = serializers.UUIDField()
    inventory_item_id = serializers.UUIDField()
    item_code = serializers.CharField(source="inventory_item.item_code")
    item_name = serializers.CharField(source="inventory_item.name")
    quantity = serializers.DecimalField(max_digits=24, decimal_places=10)
    description = serializers.CharField()


class StockOutput(serializers.Serializer):
    id = serializers.UUIDField()
    version = serializers.IntegerField()
    reference = serializers.CharField()
    description = serializers.CharField()
    document_date = serializers.DateField()
    status = serializers.CharField()
    location_id = serializers.UUIDField()
    location_name = serializers.CharField(source="location.name")
    lines = StockLineOutput(many=True)


class DateInput(StrictSerializer):
    effective_date = serializers.DateField()


class StockViewSet(TenantViewSet, viewsets.ModelViewSet):
    http_method_names = ['get', 'post', 'put', 'delete', 'head', 'options']
    spec: StockSpec
    input_class: type[StockInput]
    serializer_class: type[StockOutput]

    def get_queryset(self) -> QuerySet:
        queryset = super().get_queryset().prefetch_related("lines__inventory_item")
        if self.action == "list" and not getattr(self, "swagger_fake_view", False):
            allowed = {"page", "page_size", "reference", "status"}
            if self.spec.order_resource:
                allowed.add("order_id")
            validate_query(self.request, allowed)
            params = self.request.query_params
            if "reference" in params:
                queryset = queryset.filter(reference__exact=exact_value(self.request, "reference"))
            if "status" in params:
                queryset = queryset.filter(status=serializers.ChoiceField(
                    choices=("draft", "posted", "reversed")).run_validation(params["status"]))
            if "order_id" in params:
                queryset = queryset.filter(order_id=serializers.UUIDField().run_validation(params["order_id"]))
        return queryset

    def get_serializer_class(self) -> type[serializers.Serializer]:
        if self.action in ("create", "update"):
            return self.input_class
        return self.serializer_class

    def output(self, doc: Any, status: int = 200) -> Response:
        return Response(self.serializer_class(doc, context=self.get_serializer_context()).data, status=status,
                        headers={"ETag": f'"{doc.version}"'})

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.output(self.get_object())

    def input_business(self, request: Request) -> Business:
        business = self.business(write=True)
        actor = cast(User, request.user)
        require_module(actor, business, "inventory_items")
        require_module(actor, business, "inventory_locations")
        if self.spec.resource == "inventory_write_offs":
            require_module(actor, business, "ledger")
        if self.spec.party_resource:
            require_module(actor, business, self.spec.party_resource)
        if self.spec.order_resource and isinstance(request.data, dict) and request.data.get("order_id"):
            require_module(actor, business, self.spec.order_resource)
        return business

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.input_business(request)
        serializer = self.input_class(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        return self.output(save_stock(self.spec, business=business, actor=cast(User, request.user),
                                        data=dict(serializer.validated_data)), 201)

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.input_business(request)
        # A full replacement avoids ambiguous partial updates to order-linked lines.
        serializer = self.input_class(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        return self.output(save_stock(self.spec, business=business, actor=cast(User, request.user),
                                        data=dict(serializer.validated_data), key=self.kwargs["pk"],
                                        version=expected_version(request)))

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        delete_stock(self.spec, business=self.business(write=True), actor=cast(User, request.user), key=self.kwargs["pk"],
                     version=expected_version(request))
        return Response(status=204)

    @extend_schema(request=None, parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)])
    @action(detail=True, methods=["post"])
    def confirm(self, request: Request, **kwargs: Any) -> Response:
        business = self.business(write=True)
        StrictSerializer(data=request.data).is_valid(raise_exception=True)
        return self.output(confirm_stock(self.spec, business=business, actor=cast(User, request.user),
                                           key=self.kwargs["pk"], version=expected_version(request)))

    @extend_schema(request=DateInput, parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)])
    @action(detail=True, methods=["post"])
    def reverse(self, request: Request, **kwargs: Any) -> Response:
        business = self.business(write=True)
        serializer = DateInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.output(confirm_stock(self.spec, business=business, actor=cast(User, request.user),
                                           key=self.kwargs["pk"], version=expected_version(request),
                                           reversal_date=serializer.validated_data["effective_date"]))
