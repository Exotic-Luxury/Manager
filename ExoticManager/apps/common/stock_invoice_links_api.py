from typing import cast

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.businesses.access import require_module
from apps.common.catalog_api import CatalogViewSet
from apps.common.json_contract import StrictModelSerializer
from apps.users.models import User


class LinkSerializerBase(StrictModelSerializer):
    document_reference = serializers.CharField(source="document.reference", read_only=True)
    invoice_reference = serializers.CharField(source="invoice.reference", read_only=True)
    invoice_status = serializers.CharField(source="invoice.status", read_only=True)
    document_status = serializers.CharField(source="document.status", read_only=True)

    class Meta:
        fields = ["id", "document_id", "document_reference", "invoice_id", "invoice_reference", "invoice_status", "document_status", "is_active", "version"]
        read_only_fields = ["id", "document_reference", "invoice_reference", "invoice_status", "document_status", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("document_id", str), OpenApiParameter("invoice_id", str)]))
class InvoiceLinkViewSet(CatalogViewSet):
    invoice_resource: str
    exact_fields = ("document_id", "invoice_id")
    http_method_names = ["get", "post", "patch", "head", "options"]

    def business(self, *, write: bool = False):
        business = super().business(write=write)
        require_module(cast(User, self.request.user), business, self.invoice_resource)
        return business

