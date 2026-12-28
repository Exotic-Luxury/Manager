from typing import Any

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.depreciation_entries.models import DepreciationEntry, DepreciationLine
from apps.fixed_assets.models import FixedAsset
from apps.ledger.api import VERSION
from apps.specialized.api import DocumentFields
from apps.specialized.asset_api import (
    AssetPeriodicLineInput,
    AssetPeriodicLineOutput,
    AssetPeriodicOutput,
    AssetPeriodicViewSet,
)


class DepreciationLineInput(AssetPeriodicLineInput):
    asset_id = TenantRelatedField(source="asset", queryset=FixedAsset.objects.all())


class DepreciationEntryInput(DocumentFields):
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=DepreciationLineInput(), min_length=1, max_length=200
    )


class DepreciationLineOutput(AssetPeriodicLineOutput):
    class Meta(AssetPeriodicLineOutput.Meta):
        model = DepreciationLine


class DepreciationEntrySerializer(AssetPeriodicOutput):
    lines = DepreciationLineOutput(many=True)

    class Meta(AssetPeriodicOutput.Meta):
        model = DepreciationEntry


@extend_schema_view(
    create=extend_schema(request=DepreciationEntryInput, responses={201: DepreciationEntrySerializer}),
    update=extend_schema(
        request=DepreciationEntryInput, responses=DepreciationEntrySerializer, parameters=[VERSION]
    ),
    partial_update=extend_schema(
        request=DepreciationEntryInput, responses=DepreciationEntrySerializer, parameters=[VERSION]
    ),
    destroy=extend_schema(parameters=[VERSION]),
    list=extend_schema(parameters=[OpenApiParameter("reference", str)]),
)
class DepreciationEntryViewSet(AssetPeriodicViewSet):
    queryset = DepreciationEntry.objects.select_related("source").prefetch_related("lines__asset")
    serializer_class = DepreciationEntrySerializer
    input_class = DepreciationEntryInput
    line_model = DepreciationLine
    kind = "depreciation_entry"
    resource = "depreciation_entries"
