from django.db import models
from django.db.models import Q

from apps.common.document_models import DocumentStatus
from apps.common.models import ScopedRecord, VersionedRecord, tenant_key


class StockDocument(VersionedRecord):
    reference = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True)
    document_date = models.DateField()
    status = models.CharField(max_length=12, choices=DocumentStatus.choices, default=DocumentStatus.DRAFT)
    location = models.ForeignKey("inventory_locations.InventoryLocation", on_delete=models.PROTECT)

    class Meta(VersionedRecord.Meta):
        abstract = True
        ordering = ["-document_date", "reference", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "reference"], name="%(app_label)s_reference_unique"),
            models.CheckConstraint(condition=Q(status__in=["draft", "posted", "reversed"]),
                                   name="%(app_label)s_stock_status"),
        ]

    def __str__(self) -> str:
        return self.reference


class StockLine(ScopedRecord):
    position = models.PositiveIntegerField()
    inventory_item = models.ForeignKey("inventory_items.InventoryItem", on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=24, decimal_places=10)
    description = models.CharField(max_length=255, blank=True)

    class Meta(ScopedRecord.Meta):
        abstract = True
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["document", "position"], name="%(app_label)s_stock_position"),
            models.CheckConstraint(condition=Q(position__gte=1, quantity__gt=0),
                                   name="%(app_label)s_stock_quantity"),
        ]
