from django.db import models

from apps.specialized.asset_models import PeriodicAssetLine
from apps.specialized.models import SpecializedDocument


class DepreciationEntry(SpecializedDocument):
    pass


class DepreciationLine(PeriodicAssetLine):
    document = models.ForeignKey(DepreciationEntry, on_delete=models.CASCADE, related_name="lines")
    asset = models.ForeignKey(
        "fixed_assets.FixedAsset", on_delete=models.PROTECT, related_name="depreciations"
    )

    class Meta(PeriodicAssetLine.Meta):
        constraints = [
            *PeriodicAssetLine.Meta.constraints,
            models.UniqueConstraint(fields=["document", "position"], name="depreciation_line_position"),
            models.UniqueConstraint(fields=["document", "asset"], name="depreciation_asset_once"),
        ]
