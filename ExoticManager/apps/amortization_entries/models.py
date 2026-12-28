from django.db import models

from apps.specialized.asset_models import PeriodicAssetLine
from apps.specialized.models import SpecializedDocument


class AmortizationEntry(SpecializedDocument):
    pass


class AmortizationLine(PeriodicAssetLine):
    document = models.ForeignKey(AmortizationEntry, on_delete=models.CASCADE, related_name="lines")
    asset = models.ForeignKey(
        "intangible_assets.IntangibleAsset", on_delete=models.PROTECT, related_name="amortizations"
    )

    class Meta(PeriodicAssetLine.Meta):
        constraints = [
            *PeriodicAssetLine.Meta.constraints,
            models.UniqueConstraint(fields=["document", "position"], name="amortization_line_position"),
            models.UniqueConstraint(fields=["document", "asset"], name="amortization_asset_once"),
        ]
