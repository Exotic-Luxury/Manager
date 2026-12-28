from typing import Any

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.amortization_entries.models import AmortizationEntry, AmortizationLine
from apps.common.catalog_api import TenantRelatedField
from apps.intangible_assets.models import IntangibleAsset
from apps.ledger.api import VERSION
from apps.specialized.api import DocumentFields
from apps.specialized.asset_api import (
    AssetPeriodicLineInput,
    AssetPeriodicLineOutput,
    AssetPeriodicOutput,
    AssetPeriodicViewSet,
)


class AmortizationLineInput(AssetPeriodicLineInput):
    asset_id = TenantRelatedField(source="asset", queryset=IntangibleAsset.objects.all())


class AmortizationEntryInput(DocumentFields):
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=AmortizationLineInput(), min_length=1, max_length=200
    )


class AmortizationLineOutput(AssetPeriodicLineOutput):
    class Meta(AssetPeriodicLineOutput.Meta):
        model = AmortizationLine


class AmortizationEntrySerializer(AssetPeriodicOutput):
    lines = AmortizationLineOutput(many=True)

    class Meta(AssetPeriodicOutput.Meta):
        model = AmortizationEntry


@extend_schema_view(
    create=extend_schema(request=AmortizationEntryInput, responses={201: AmortizationEntrySerializer}),
    update=extend_schema(
        request=AmortizationEntryInput, responses=AmortizationEntrySerializer, parameters=[VERSION]
    ),
    partial_update=extend_schema(
        request=AmortizationEntryInput, responses=AmortizationEntrySerializer, parameters=[VERSION]
    ),
    destroy=extend_schema(parameters=[VERSION]),
    list=extend_schema(parameters=[OpenApiParameter("reference", str)]),
)
class AmortizationEntryViewSet(AssetPeriodicViewSet):
    queryset = AmortizationEntry.objects.select_related("source").prefetch_related("lines__asset")
    serializer_class = AmortizationEntrySerializer
    input_class = AmortizationEntryInput
    line_model = AmortizationLine
    kind = "amortization_entry"
    resource = "amortization_entries"
