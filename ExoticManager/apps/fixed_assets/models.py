from django.db import models

from apps.common.models import VersionedNamedRecord, tenant_key
from apps.specialized.asset_models import AcquisitionBase, AssetCatalog, DisposalBase


class FixedAsset(AssetCatalog):
    pass


class AssetComponent(VersionedNamedRecord):
    asset = models.ForeignKey(FixedAsset, on_delete=models.PROTECT, related_name="components")
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["asset", "name"], name="fixed_asset_component_unique"),
        ]


class AssetAcquisition(AcquisitionBase):
    asset = models.ForeignKey(FixedAsset, on_delete=models.PROTECT, related_name="acquisitions")
    component = models.ForeignKey(AssetComponent, null=True, blank=True, on_delete=models.PROTECT)

    def clean(self) -> None:
        from django.core.exceptions import ValidationError

        super().clean()
        if self.component and self.component.asset_id != self.asset_id:
            raise ValidationError("El componente pertenece a otro activo.")


class AssetDisposal(DisposalBase):
    asset = models.ForeignKey(FixedAsset, on_delete=models.PROTECT, related_name="disposals")
