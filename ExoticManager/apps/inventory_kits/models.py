from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.models import VersionedNamedRecord, VersionedRecord, tenant_key
from apps.ledger.models import AccountKind, AccountRole


class InventoryKit(VersionedNamedRecord):
    item_code = models.CharField(max_length=255, blank=True)
    unit_name = models.CharField(max_length=32, blank=True)
    description = models.TextField(blank=True)
    sales_price = models.DecimalField(max_digits=24, decimal_places=10, default=Decimal(0))
    sales_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    tax_code = models.ForeignKey("taxes.TaxCode", null=True, blank=True, on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        indexes = [models.Index(fields=["business", "item_code"], name="inventory_kit_code_idx")]
        constraints = [tenant_key(), models.CheckConstraint(condition=Q(sales_price__gte=0), name="inventory_kit_price")]

    def clean(self) -> None:
        super().clean()
        if self.sales_account_id and (
            self.sales_account.group.kind != AccountKind.INCOME or self.sales_account.role != AccountRole.GENERAL
        ):
            raise ValidationError({"sales_account": "Seleccione una cuenta general de ingresos."})


class InventoryKitComponent(VersionedRecord):
    kit = models.ForeignKey(InventoryKit, on_delete=models.CASCADE, related_name="components")
    inventory_item = models.ForeignKey("inventory_items.InventoryItem", on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=24, decimal_places=10)

    class Meta(VersionedRecord.Meta):
        ordering = ["inventory_item__name", "id"]
        constraints = [
            tenant_key(),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="inventory_kit_component_quantity"),
            models.UniqueConstraint(fields=["kit", "inventory_item"], name="inventory_kit_component_unique"),
        ]
