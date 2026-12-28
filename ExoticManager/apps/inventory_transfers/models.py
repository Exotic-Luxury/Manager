from django.db import models
from django.db.models import F, Q

from apps.common.stock_models import StockDocument, StockLine


class InventoryTransfer(StockDocument):
    destination = models.ForeignKey("inventory_locations.InventoryLocation", on_delete=models.PROTECT,
                                    related_name="incoming_transfers")

    class Meta(StockDocument.Meta):
        constraints = [
            *StockDocument.Meta.constraints,
            models.CheckConstraint(condition=~Q(location=F("destination")), name="transfer_distinct_locations"),
        ]


class InventoryTransferLine(StockLine):
    document = models.ForeignKey(InventoryTransfer, on_delete=models.CASCADE, related_name="lines")
