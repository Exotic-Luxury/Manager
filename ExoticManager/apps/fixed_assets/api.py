from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer
from apps.fixed_assets.models import AssetAcquisition, AssetComponent, AssetDisposal, FixedAsset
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


class FixedAssetSerializer(AssetSerializer):
    class Meta(AssetSerializer.Meta):
        model = FixedAsset


class FixedAssetViewSet(AssetViewSet):
    queryset = FixedAsset.objects.select_related(
        "cost_account", "accumulated_account", "expense_account", "disposal_account"
    )
    serializer_class = FixedAssetSerializer
    resource = "fixed_assets"


class AssetAcquisitionInput(AcquisitionFields):
    asset_id = TenantRelatedField(source="asset", queryset=FixedAsset.objects.all())
    component_id = TenantRelatedField(
        source="component", queryset=AssetComponent.objects.all(), allow_null=True, required=False
    )


class AssetAcquisitionSerializer(AssetTransactionOutput):
    offset_account_id = serializers.UUIDField()
    component_id = serializers.UUIDField(allow_null=True)

    class Meta(AssetTransactionOutput.Meta):
        model = AssetAcquisition
        fields = [*AssetTransactionOutput.Meta.fields, "offset_account_id", "amount_base", "component_id"]
        read_only_fields = fields


@extend_schema_view(
    create=extend_schema(request=AssetAcquisitionInput, responses={201: AssetAcquisitionSerializer}),
    update=extend_schema(
        request=AssetAcquisitionInput, responses=AssetAcquisitionSerializer, parameters=[VERSION]
    ),
    partial_update=extend_schema(
        request=AssetAcquisitionInput, responses=AssetAcquisitionSerializer, parameters=[VERSION]
    ),
    destroy=extend_schema(parameters=[VERSION]),
    list=extend_schema(parameters=[OpenApiParameter("reference", str), OpenApiParameter("asset_id", str)]),
)
class AssetAcquisitionViewSet(AcquisitionViewSet):
    queryset = AssetAcquisition.objects.select_related("asset", "source")
    serializer_class = AssetAcquisitionSerializer
    input_class = AssetAcquisitionInput
    kind = "fixed_asset_acquisition"
    resource = "fixed_assets"


class AssetDisposalInput(DisposalFields):
    asset_id = TenantRelatedField(source="asset", queryset=FixedAsset.objects.all())


class AssetDisposalSerializer(AssetTransactionOutput):
    proceeds_account_id = serializers.UUIDField(allow_null=True)

    class Meta(AssetTransactionOutput.Meta):
        model = AssetDisposal
        fields = [
            *AssetTransactionOutput.Meta.fields,
            "proceeds_account_id",
            "proceeds_base",
            "cost_base",
            "accumulated_base",
        ]
        read_only_fields = fields


@extend_schema_view(
    create=extend_schema(request=AssetDisposalInput, responses={201: AssetDisposalSerializer}),
    update=extend_schema(request=AssetDisposalInput, responses=AssetDisposalSerializer, parameters=[VERSION]),
    partial_update=extend_schema(
        request=AssetDisposalInput, responses=AssetDisposalSerializer, parameters=[VERSION]
    ),
    destroy=extend_schema(parameters=[VERSION]),
    list=extend_schema(parameters=[OpenApiParameter("reference", str), OpenApiParameter("asset_id", str)]),
)
class AssetDisposalViewSet(DisposalViewSet):
    queryset = AssetDisposal.objects.select_related("asset", "source")
    serializer_class = AssetDisposalSerializer
    input_class = AssetDisposalInput
    kind = "fixed_asset_disposal"
    resource = "fixed_assets"


class AssetComponentSerializer(StrictModelSerializer):
    asset_id = TenantRelatedField(source="asset", queryset=FixedAsset.objects.all())

    class Meta:
        model = AssetComponent
        fields = ["id", "asset_id", "name", "description", "is_active", "version"]
        read_only_fields = ["id", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("asset_id", str)]))
class AssetComponentViewSet(CatalogViewSet):
    queryset = AssetComponent.objects.all()
    serializer_class = AssetComponentSerializer
    resource = "fixed_assets"
    exact_fields = ("asset_id",)
