from decimal import Decimal

from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, tenant_key
from apps.specialized.models import SpecializedDocument


class ProductionOrder(SpecializedDocument):
    location = models.ForeignKey("inventory_locations.InventoryLocation", on_delete=models.PROTECT)

    class Meta(SpecializedDocument.Meta):
        constraints = [
            tenant_key(),
            models.CheckConstraint(
                condition=Q(status="draft", source__isnull=True, posted_at__isnull=True, total_base=0)
                | Q(status__in=["posted", "reversed"], posted_at__isnull=False, source__isnull=False, total_base__gt=0)
                | Q(status__in=["posted", "reversed"], posted_at__isnull=False, source__isnull=True, total_base=0),
                name="production_order_status",
            ),
        ]


class LineKind(models.TextChoices):
    MATERIAL = "material", "Materia prima"
    FINISHED = "finished", "Producto terminado"
    OVERHEAD = "overhead", "Costo adicional"


class ProductionOrderLine(ScopedRecord):
    document = models.ForeignKey(ProductionOrder, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveIntegerField()
    kind = models.CharField(max_length=10, choices=LineKind.choices)
    inventory_item = models.ForeignKey("inventory_items.InventoryItem", null=True, blank=True, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=24, decimal_places=10, default=Decimal(0))
    account = models.ForeignKey("ledger.Account", null=True, blank=True, on_delete=models.PROTECT)
    amount_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)

    class Meta(ScopedRecord.Meta):
        ordering = ["position", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["document", "position"], name="production_line_position"),
            models.UniqueConstraint(fields=["document", "inventory_item"], condition=Q(inventory_item__isnull=False), name="production_line_item_once"),
            models.UniqueConstraint(fields=["document"], condition=Q(kind=LineKind.FINISHED), name="production_one_finished"),
            models.CheckConstraint(
                condition=Q(kind__in=[LineKind.MATERIAL, LineKind.FINISHED], inventory_item__isnull=False, quantity__gt=0, account__isnull=True, amount_base=0, division__isnull=True)
                | Q(kind=LineKind.OVERHEAD, inventory_item__isnull=True, quantity=0, account__isnull=False, amount_base__gt=0),
                name="production_line_fields",
            ),
        ]
