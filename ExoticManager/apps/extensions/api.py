from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view

from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer
from apps.extensions.models import ExtensionConfiguration, ExtensionRegistration


class ExtensionSerializer(StrictModelSerializer):
    class Meta:
        model = ExtensionRegistration
        fields = ["id", "code", "name", "description", "url", "is_active", "version"]
        read_only_fields = ["id", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class ExtensionViewSet(CatalogViewSet):
    queryset = ExtensionRegistration.objects.all()
    serializer_class = ExtensionSerializer
    resource = "extensions"
    exact_fields = ("code",)


class ConfigurationSerializer(StrictModelSerializer):
    extension_id = TenantRelatedField(source="extension", queryset=ExtensionRegistration.objects.all())

    class Meta:
        model = ExtensionConfiguration
        fields = ["id", "extension_id", "manifest", "version"]
        read_only_fields = ["id", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("extension_id", str)]))
class ExtensionConfigurationViewSet(CatalogViewSet):
    queryset = ExtensionConfiguration.objects.all()
    serializer_class = ConfigurationSerializer
    resource = "extensions"
    exact_fields = ("extension_id",)
