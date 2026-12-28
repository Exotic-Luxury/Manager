from django.db import models

from apps.specialized.asset_models import AcquisitionBase, AssetCatalog, DisposalBase


class IntangibleAsset(AssetCatalog):
    pass


class IntangibleAcquisition(AcquisitionBase):
    asset = models.ForeignKey(IntangibleAsset, on_delete=models.PROTECT, related_name="acquisitions")


class IntangibleDisposal(DisposalBase):
    asset = models.ForeignKey(IntangibleAsset, on_delete=models.PROTECT, related_name="disposals")
