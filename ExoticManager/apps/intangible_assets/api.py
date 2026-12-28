from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.intangible_assets.models import IntangibleAcquisition, IntangibleAsset, IntangibleDisposal
from apps.ledger.api import VERSION
from apps.specialized.asset_api import (
    AcquisitionFields,
    AcquisitionViewSet,
    AssetSerializer,
    AssetTransactionOutput,
    AssetViewSet,
    DisposalFields,
    DisposalViewSet,
)


class IntangibleAssetSerializer(AssetSerializer):
    class Meta(AssetSerializer.Meta):
        model = IntangibleAsset


class IntangibleAssetViewSet(AssetViewSet):
    queryset = IntangibleAsset.objects.select_related(
        "cost_account", "accumulated_account", "expense_account", "disposal_account"
    )
    serializer_class = IntangibleAssetSerializer
    resource = "intangible_assets"


class IntangibleAcquisitionInput(AcquisitionFields):
    asset_id = TenantRelatedField(source="asset", queryset=IntangibleAsset.objects.all())


class IntangibleAcquisitionSerializer(AssetTransactionOutput):
    offset_account_id = serializers.UUIDField()

    class Meta(AssetTransactionOutput.Meta):
        model = IntangibleAcquisition
        fields = [*AssetTransactionOutput.Meta.fields, "offset_account_id", "amount_base"]
        read_only_fields = fields


@extend_schema_view(
    create=extend_schema(
        request=IntangibleAcquisitionInput, responses={201: IntangibleAcquisitionSerializer}
    ),
    update=extend_schema(
        request=IntangibleAcquisitionInput, responses=IntangibleAcquisitionSerializer, parameters=[VERSION]
    ),
    partial_update=extend_schema(
        request=IntangibleAcquisitionInput, responses=IntangibleAcquisitionSerializer, parameters=[VERSION]
    ),
    destroy=extend_schema(parameters=[VERSION]),
    list=extend_schema(parameters=[OpenApiParameter("reference", str), OpenApiParameter("asset_id", str)]),
)
class IntangibleAcquisitionViewSet(AcquisitionViewSet):
    queryset = IntangibleAcquisition.objects.select_related("asset", "source")
    serializer_class = IntangibleAcquisitionSerializer
    input_class = IntangibleAcquisitionInput
    kind = "intangible_asset_acquisition"
    resource = "intangible_assets"


class IntangibleDisposalInput(DisposalFields):
    asset_id = TenantRelatedField(source="asset", queryset=IntangibleAsset.objects.all())


class IntangibleDisposalSerializer(AssetTransactionOutput):
    proceeds_account_id = serializers.UUIDField(allow_null=True)

    class Meta(AssetTransactionOutput.Meta):
        model = IntangibleDisposal
        fields = [
            *AssetTransactionOutput.Meta.fields,
            "proceeds_account_id",
            "proceeds_base",
            "cost_base",
            "accumulated_base",
        ]
        read_only_fields = fields


@extend_schema_view(
    create=extend_schema(request=IntangibleDisposalInput, responses={201: IntangibleDisposalSerializer}),
    update=extend_schema(
        request=IntangibleDisposalInput, responses=IntangibleDisposalSerializer, parameters=[VERSION]
    ),
    partial_update=extend_schema(
        request=IntangibleDisposalInput, responses=IntangibleDisposalSerializer, parameters=[VERSION]
    ),
    destroy=extend_schema(parameters=[VERSION]),
    list=extend_schema(parameters=[OpenApiParameter("reference", str), OpenApiParameter("asset_id", str)]),
)
class IntangibleDisposalViewSet(DisposalViewSet):
    queryset = IntangibleDisposal.objects.select_related("asset", "source")
    serializer_class = IntangibleDisposalSerializer
    input_class = IntangibleDisposalInput
    kind = "intangible_asset_disposal"
    resource = "intangible_assets"
