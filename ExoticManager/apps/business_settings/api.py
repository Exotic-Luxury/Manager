from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from rest_framework import serializers

from apps.business_settings.models import BusinessSettings
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer
from apps.ledger.models import Account, AccountRole


class BusinessSettingsSerializer(StrictModelSerializer):
    exchange_difference_account_id = TenantRelatedField(
        source="exchange_difference_account",
        queryset=Account.objects.filter(role=AccountRole.GENERAL),
        allow_null=True,
        required=False,
    )
    reverse_charge_account_id = TenantRelatedField(
        source="reverse_charge_account",
        queryset=Account.objects.filter(role=AccountRole.TAX),
        allow_null=True,
        required=False,
    )

    def validate_timezone(self, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise serializers.ValidationError("Zona horaria inválida.") from exc
        return value

    class Meta:
        model = BusinessSettings
        fields = [
            "id",
            "legal_name",
            "billing_address",
            "locale",
            "timezone",
            "exchange_difference_account_id",
            "reverse_charge_account_id",
            "version",
        ]
        read_only_fields = ["id", "version"]


class SettingsViewSet(CatalogViewSet):
    queryset = BusinessSettings.objects.order_by("id")
    serializer_class = BusinessSettingsSerializer
    resource = "business_settings"
    http_method_names = ["get", "patch", "put", "head", "options"]
