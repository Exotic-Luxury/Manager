from uuid import UUID

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.common.json_contract import StrictSerializer
from apps.common.money import ExactDecimalField
from apps.inventory_items.models import InventoryValueAdjustment
from apps.ledger.models import Account, AccountKind, AccountRole


class UnitCostInput(StrictSerializer):
    effective_date = serializers.DateField()
    unit_cost_base = ExactDecimalField(max_digits=24, decimal_places=10, min_value=0)


class UnitCostOutput(serializers.Serializer):
    id = serializers.UUIDField()
    effective_date = serializers.DateField()
    unit_cost_base = serializers.DecimalField(max_digits=24, decimal_places=10)


class InventoryAdjustmentInput(StrictSerializer):
    effective_date = serializers.DateField()
    target_value_base = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)
    expense_account_id = TenantRelatedField(source="expense_account", queryset=Account.objects.filter(
        is_active=True, role=AccountRole.GENERAL, group__kind=AccountKind.EXPENSE))
    reason = serializers.CharField(max_length=255)


class InventoryAdjustmentReverseInput(StrictSerializer):
    effective_date = serializers.DateField()
    reason = serializers.CharField(max_length=255)


class InventoryAdjustmentOutput(serializers.Serializer):
    id = serializers.UUIDField()
    effective_date = serializers.DateField()
    previous_value_base = serializers.DecimalField(max_digits=24, decimal_places=8)
    target_value_base = serializers.DecimalField(max_digits=24, decimal_places=8)
    expense_account_id = serializers.UUIDField()
    reason = serializers.CharField()
    posting_id = serializers.SerializerMethodField()
    reversal_posting_id = serializers.SerializerMethodField()
    reversal_date = serializers.SerializerMethodField()

    def layer(self, obj: InventoryValueAdjustment, *, reversal: bool):
        return next((row for row in obj.stockcostlayer_set.all() if bool(row.reversal_of_id) == reversal), None)

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_posting_id(self, obj: InventoryValueAdjustment) -> UUID | None:
        layer = self.layer(obj, reversal=False)
        return layer.posting_id if layer and "ledger" in self.context["allowed"] else None

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_reversal_posting_id(self, obj: InventoryValueAdjustment) -> UUID | None:
        layer = self.layer(obj, reversal=True)
        return layer.posting_id if layer and "ledger" in self.context["allowed"] else None

    @extend_schema_field(serializers.DateField(allow_null=True))
    def get_reversal_date(self, obj: InventoryValueAdjustment) -> str | None:
        layer = self.layer(obj, reversal=True)
        return layer.effective_date.isoformat() if layer else None
