from typing import Any, cast

from django.apps import apps
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.businesses.access import module_access, require_module
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer
from apps.common.related_labels import populate_related_labels
from apps.folders.models import Folder, FolderMembership
from apps.users.models import User

TARGETS = {
    "customers": "customers.Customer",
    "suppliers": "suppliers.Supplier",
    "projects": "projects.Project",
    "sales_quotes": "sales_quotes.SalesQuote",
    "sales_orders": "sales_orders.SalesOrder",
    "sales_invoices": "sales_invoices.SalesInvoice",
    "purchase_quotes": "purchase_quotes.PurchaseQuote",
    "purchase_orders": "purchase_orders.PurchaseOrder",
    "purchase_invoices": "purchase_invoices.PurchaseInvoice",
    "credit_notes": "credit_notes.CreditNote",
    "debit_notes": "debit_notes.DebitNote",
    "payments": "payments.Payment",
    "receipts": "receipts.Receipt",
    "journal_entries": "journal_entries.JournalEntry",
    "inventory_items": "inventory_items.InventoryItem",
    "employees": "employees.Employee",
    "fixed_assets": "fixed_assets.FixedAsset",
    "intangible_assets": "intangible_assets.IntangibleAsset",
}


class FolderSerializer(StrictModelSerializer):
    class Meta:
        model = Folder
        fields = ["id", "name", "description", "version"]
        read_only_fields = ["id", "version"]


class FolderViewSet(CatalogViewSet):
    queryset = Folder.objects.all()
    serializer_class = FolderSerializer
    resource = "folders"


class MembershipListSerializer(serializers.ListSerializer):
    def to_representation(self, data):
        records = list(data.all() if hasattr(data, "all") else data)
        populate_related_labels(records, TARGETS, "object_id", ("reference", "name"))
        return super().to_representation(records)


class MembershipSerializer(StrictModelSerializer):
    folder_id = TenantRelatedField(source="folder", queryset=Folder.objects.all())
    resource = serializers.ChoiceField(choices=tuple(TARGETS))
    object_id = serializers.UUIDField()
    object_name = serializers.SerializerMethodField()

    def get_object_name(self, obj: FolderMembership) -> str:
        if hasattr(obj, "_related_label"):
            return obj._related_label
        model = apps.get_model(TARGETS[obj.resource])
        record = model._default_manager.filter(pk=obj.object_id, business_id=obj.business_id).first()
        return (
            (getattr(record, "reference", "") or getattr(record, "name", "") or str(obj.object_id))
            if record
            else str(obj.object_id)
        )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        view = self.context["view"]
        business = view.business(write=True)
        actor = cast(User, view.request.user)
        resource = attrs.get("resource", getattr(self.instance, "resource", None))
        object_id = attrs.get("object_id", getattr(self.instance, "object_id", None))
        if not isinstance(resource, str) or resource not in TARGETS:
            raise serializers.ValidationError("Seleccione un módulo compatible.")
        require_module(actor, business, resource)
        if (
            not apps.get_model(TARGETS[resource])
            ._default_manager.filter(business=business, pk=object_id)
            .exists()
        ):
            raise serializers.ValidationError("El registro no existe en la empresa.")
        return attrs

    class Meta:
        model = FolderMembership
        list_serializer_class = MembershipListSerializer
        fields = ["id", "folder_id", "resource", "object_id", "object_name", "version"]
        read_only_fields = ["id", "version", "object_name"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("folder_id", str)]))
class FolderMembershipViewSet(CatalogViewSet):
    queryset = FolderMembership.objects.order_by("created_at", "id")
    serializer_class = MembershipSerializer
    resource = "folders"
    exact_fields = ("folder_id",)

    def get_queryset(self):
        records = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return records
        permitted = [item.code for item in module_access(cast(User, self.request.user), self.business())]
        return records.filter(resource__in=permitted)
