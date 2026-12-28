from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view

from apps.common.catalog_api import CatalogViewSet
from apps.common.json_contract import StrictModelSerializer
from apps.divisions.models import Division


class DivisionSerializer(StrictModelSerializer):
    class Meta:
        model = Division
        fields = ["id", "code", "name", "is_active", "version"]
        read_only_fields = ["id", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class DivisionViewSet(CatalogViewSet):
    queryset = Division.objects.all()
    serializer_class = DivisionSerializer
    resource = "divisions"
    exact_fields = ("code",)
