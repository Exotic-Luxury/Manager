from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, VersionedNamedRecord, tenant_key
from apps.ledger.models import AccountKind, AccountRole


class ValuationMethod(models.TextChoices):
    WEIGHTED_AVERAGE = "weighted_average_cost", "Promedio móvil"
    FIFO = "first_in_first_out", "FIFO"
    MANUAL = "manual", "Costo manual"


class InventoryItem(VersionedNamedRecord):
    item_code = models.CharField(max_length=255, blank=True)
    unit_name = models.CharField(max_length=32, blank=True)
    valuation_method = models.CharField(max_length=24, choices=ValuationMethod.choices, default=ValuationMethod.WEIGHTED_AVERAGE)
    sales_price = models.DecimalField(max_digits=24, decimal_places=10, default=Decimal(0))
    purchase_price = models.DecimalField(max_digits=24, decimal_places=10, default=Decimal(0))
    inventory_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    sales_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cost_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    tax_code = models.ForeignKey("taxes.TaxCode", null=True, blank=True, on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.CheckConstraint(condition=Q(valuation_method__in=ValuationMethod.values), name="inventory_valuation_method_valid"),
            models.CheckConstraint(
                condition=Q(sales_price__gte=0, purchase_price__gte=0), name="inventory_prices"
            ),
        ]
        indexes = [models.Index(fields=["business", "item_code"], name="inventory_business_code_idx"),
            models.Index(fields=["business", "name", "id"], name="inventory_business_name_idx"),
        ]

    def clean(self) -> None:
        super().clean()
        if self.inventory_account is not None and self.inventory_account.role != AccountRole.INVENTORY:
            raise ValidationError({"inventory_account": "Seleccione una cuenta de inventario."})
        if self.sales_account is not None and self.sales_account.group.kind != AccountKind.INCOME:
            raise ValidationError({"sales_account": "Seleccione una cuenta de ingresos."})
        if self.cost_account is not None and (
            self.cost_account.group.kind != AccountKind.EXPENSE or self.cost_account.role != AccountRole.GENERAL
        ):
            raise ValidationError({"cost_account": "Seleccione una cuenta de gasto general para el costo de ventas."})
        if not self._state.adding and StockCostLayer.objects.filter(inventory_item=self).exclude(
            inventory_account_id=self.inventory_account_id
        ).exists():
            raise ValidationError({"inventory_account": "La cuenta de inventario ya tiene movimientos de valoración."})
        if not self._state.adding and (StockCostLayer.objects.filter(inventory_item=self).exists() or InventoryUnitCost.objects.filter(inventory_item=self).exists()):
            old_method = InventoryItem.objects.filter(pk=self.pk).values_list("valuation_method", flat=True).first()
            if self.valuation_method != old_method:
                raise ValidationError({"valuation_method": "El método de valoración ya tiene movimientos registrados."})


class StockMovement(ScopedRecord):
    """Immutable physical quantity, in the item's unit of measure."""
    inventory_item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT)
    location = models.ForeignKey("inventory_locations.InventoryLocation", on_delete=models.PROTECT)
    effective_date = models.DateField()
    quantity = models.DecimalField(max_digits=24, decimal_places=10)
    receipt_line = models.ForeignKey("goods_receipts.GoodsReceiptLine", null=True, on_delete=models.PROTECT)
    delivery_line = models.ForeignKey("delivery_notes.DeliveryNoteLine", null=True, on_delete=models.PROTECT)
    transfer_line = models.ForeignKey("inventory_transfers.InventoryTransferLine", null=True, on_delete=models.PROTECT)
    write_off_line = models.ForeignKey("inventory_write_offs.InventoryWriteOffLine", null=True, on_delete=models.PROTECT)
    credit_note_line = models.ForeignKey("credit_notes.CreditNoteLine", null=True, on_delete=models.PROTECT)
    debit_note_line = models.ForeignKey("debit_notes.DebitNoteLine", null=True, on_delete=models.PROTECT)
    production_line = models.ForeignKey("production_orders.ProductionOrderLine", null=True, on_delete=models.PROTECT)
    opening_location = models.ForeignKey("opening_balances.OpeningInventoryLocation", null=True, on_delete=models.PROTECT)
    reversal_of = models.OneToOneField("self", null=True, on_delete=models.PROTECT, related_name="reversal")

    class Meta(ScopedRecord.Meta):
        constraints = [
            tenant_key(),
            models.CheckConstraint(condition=~Q(quantity=0), name="stock_movement_nonzero"),
            models.CheckConstraint(condition=(((
                Q(receipt_line__isnull=False, delivery_line__isnull=True, transfer_line__isnull=True, write_off_line__isnull=True, credit_note_line__isnull=True, debit_note_line__isnull=True)
                | Q(receipt_line__isnull=True, delivery_line__isnull=False, transfer_line__isnull=True, write_off_line__isnull=True, credit_note_line__isnull=True, debit_note_line__isnull=True)
                | Q(receipt_line__isnull=True, delivery_line__isnull=True, transfer_line__isnull=False, write_off_line__isnull=True, credit_note_line__isnull=True, debit_note_line__isnull=True)
                | Q(receipt_line__isnull=True, delivery_line__isnull=True, transfer_line__isnull=True, write_off_line__isnull=False, credit_note_line__isnull=True, debit_note_line__isnull=True)
                | Q(receipt_line__isnull=True, delivery_line__isnull=True, transfer_line__isnull=True, write_off_line__isnull=True, credit_note_line__isnull=False, debit_note_line__isnull=True)
                | Q(receipt_line__isnull=True, delivery_line__isnull=True, transfer_line__isnull=True, write_off_line__isnull=True, credit_note_line__isnull=True, debit_note_line__isnull=False)
            ) & Q(production_line__isnull=True) | Q(production_line__isnull=False,receipt_line__isnull=True,delivery_line__isnull=True,transfer_line__isnull=True,write_off_line__isnull=True,credit_note_line__isnull=True,debit_note_line__isnull=True)) & Q(opening_location__isnull=True) | Q(opening_location__isnull=False,production_line__isnull=True,receipt_line__isnull=True,delivery_line__isnull=True,transfer_line__isnull=True,write_off_line__isnull=True,credit_note_line__isnull=True,debit_note_line__isnull=True)), name="stock_movement_one_source"),
            models.UniqueConstraint(fields=["production_line"], condition=Q(production_line__isnull=False, reversal_of__isnull=True), name="stock_original_production_line"),
            models.UniqueConstraint(fields=["opening_location"], condition=Q(opening_location__isnull=False,reversal_of__isnull=True), name="stock_original_opening_location"),
        ]
        indexes = [models.Index(fields=["business", "location", "inventory_item", "effective_date"],
                                 name="stock_location_item_day_idx")]


class InventoryUnitCost(ScopedRecord):
    """Effective-dated cost in the company's base currency."""
    inventory_item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="unit_costs")
    effective_date = models.DateField()
    unit_cost_base = models.DecimalField(max_digits=24, decimal_places=10)
    legacy_reference_only = models.BooleanField(default=False)
    created_by = models.ForeignKey("users.User", on_delete=models.PROTECT)

    class Meta(ScopedRecord.Meta):
        ordering = ["-effective_date", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["inventory_item", "effective_date"], name="inventory_unit_cost_day"),
            models.CheckConstraint(condition=Q(unit_cost_base__gte=0), name="inventory_unit_cost_nonnegative"),
        ]


class InventoryValueAdjustment(ScopedRecord):
    """Explicit change in carrying value, without changing ownership quantities."""
    inventory_item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="value_adjustments")
    effective_date = models.DateField()
    previous_value_base = models.DecimalField(max_digits=24, decimal_places=8)
    target_value_base = models.DecimalField(max_digits=24, decimal_places=8)
    expense_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT)
    reason = models.CharField(max_length=255)
    created_by = models.ForeignKey("users.User", on_delete=models.PROTECT)

    class Meta(ScopedRecord.Meta):
        constraints = [
            tenant_key(),
            models.CheckConstraint(condition=Q(previous_value_base__gte=0, target_value_base__gte=0)
                                   & ~Q(previous_value_base=models.F("target_value_base")), name="inventory_adjustment_values"),
        ]


class StockCostLayer(ScopedRecord):
    """Chronological, immutable ownership and carrying value in base currency."""
    inventory_item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="cost_layers")
    inventory_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    expense_account = models.ForeignKey("ledger.Account", null=True, on_delete=models.PROTECT, related_name="+")
    purchase_line = models.ForeignKey("purchase_invoices.PurchaseInvoiceLine", null=True, on_delete=models.PROTECT)
    sales_line = models.ForeignKey("sales_invoices.SalesInvoiceLine", null=True, on_delete=models.PROTECT)
    write_off_line = models.ForeignKey("inventory_write_offs.InventoryWriteOffLine", null=True, on_delete=models.PROTECT)
    credit_note_line = models.ForeignKey("credit_notes.CreditNoteLine", null=True, on_delete=models.PROTECT)
    debit_note_line = models.ForeignKey("debit_notes.DebitNoteLine", null=True, on_delete=models.PROTECT)
    return_of = models.ForeignKey("self", null=True, on_delete=models.PROTECT, related_name="inventory_returns")
    manual_unit_cost = models.ForeignKey(InventoryUnitCost, null=True, on_delete=models.PROTECT)
    adjustment = models.ForeignKey(InventoryValueAdjustment, null=True, on_delete=models.PROTECT)
    posting = models.ForeignKey("ledger.Posting", null=True, on_delete=models.PROTECT, related_name="stock_cost_layers")
    production_line = models.ForeignKey("production_orders.ProductionOrderLine", null=True, on_delete=models.PROTECT)
    opening_item = models.ForeignKey("opening_balances.OpeningInventoryItem", null=True, on_delete=models.PROTECT)
    reversal_of = models.OneToOneField("self", null=True, on_delete=models.PROTECT, related_name="reversal")
    ordinal = models.PositiveBigIntegerField()
    effective_date = models.DateField()
    quantity = models.DecimalField(max_digits=24, decimal_places=10)
    value_base = models.DecimalField(max_digits=24, decimal_places=8)
    balance_quantity = models.DecimalField(max_digits=34, decimal_places=10)
    balance_value_base = models.DecimalField(max_digits=34, decimal_places=8)

    class Meta(ScopedRecord.Meta):
        indexes = [
            models.Index(fields=["business", "inventory_account", "effective_date"], name="stock_cost_account_date_idx")
        ]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "inventory_item", "ordinal"], name="stock_cost_ordinal_unique"),
            models.CheckConstraint(condition=Q(ordinal__gte=1, balance_quantity__gte=0, balance_value_base__gte=0)
                                  & (Q(adjustment__isnull=False, quantity=0) & ~Q(value_base=0)
                                     | Q(adjustment__isnull=True) & (Q(quantity__gt=0, value_base__gte=0) | Q(quantity__lt=0, value_base__lte=0)))
                                  & (~Q(balance_quantity=0) | Q(balance_value_base=0)), name="stock_cost_balances"),
            models.CheckConstraint(condition=(((
                Q(purchase_line__isnull=False, sales_line__isnull=True, write_off_line__isnull=True, credit_note_line__isnull=True, debit_note_line__isnull=True, adjustment__isnull=True, expense_account__isnull=True, return_of__isnull=True, manual_unit_cost__isnull=True)
                | Q(purchase_line__isnull=True, sales_line__isnull=False, write_off_line__isnull=True, credit_note_line__isnull=True, debit_note_line__isnull=True, adjustment__isnull=True, expense_account__isnull=False, return_of__isnull=True)
                | Q(purchase_line__isnull=True, sales_line__isnull=True, write_off_line__isnull=False, credit_note_line__isnull=True, debit_note_line__isnull=True, adjustment__isnull=True, expense_account__isnull=False, return_of__isnull=True)
                | Q(purchase_line__isnull=True, sales_line__isnull=True, write_off_line__isnull=True, credit_note_line__isnull=False, debit_note_line__isnull=True, adjustment__isnull=True, expense_account__isnull=False, return_of__isnull=False, manual_unit_cost__isnull=True)
                | Q(purchase_line__isnull=True, sales_line__isnull=True, write_off_line__isnull=True, credit_note_line__isnull=True, debit_note_line__isnull=False, adjustment__isnull=True, expense_account__isnull=True, return_of__isnull=False, manual_unit_cost__isnull=True)
                | Q(purchase_line__isnull=True, sales_line__isnull=True, write_off_line__isnull=True, credit_note_line__isnull=True, debit_note_line__isnull=True, adjustment__isnull=False, expense_account__isnull=False, return_of__isnull=True, manual_unit_cost__isnull=True)
            ) & Q(production_line__isnull=True) | Q(production_line__isnull=False,purchase_line__isnull=True,sales_line__isnull=True,write_off_line__isnull=True,credit_note_line__isnull=True,debit_note_line__isnull=True,adjustment__isnull=True,expense_account__isnull=True,return_of__isnull=True)) & Q(opening_item__isnull=True) | Q(opening_item__isnull=False,production_line__isnull=True,purchase_line__isnull=True,sales_line__isnull=True,write_off_line__isnull=True,credit_note_line__isnull=True,debit_note_line__isnull=True,adjustment__isnull=True,expense_account__isnull=True,return_of__isnull=True,manual_unit_cost__isnull=True)), name="stock_cost_one_source"),
            *[
                models.UniqueConstraint(fields=[field], condition=Q(reversal_of__isnull=True, **{f"{field}__isnull": False}),
                                        name=f"stock_cost_original_{field}")
                for field in ("purchase_line", "sales_line", "write_off_line", "adjustment", "credit_note_line", "debit_note_line", "production_line", "opening_item")
            ],
        ]


class UnvaluedInventorySource(ScopedRecord):
    """Sources posted before the introduction of the ownership subledger."""
    source = models.OneToOneField("ledger.AccountingSource", on_delete=models.PROTECT, related_name="unvalued_inventory")


class StockCostAllocation(ScopedRecord):
    """Cantidad y valor de un lote propio consumido por una salida FIFO."""
    lot_layer = models.ForeignKey(StockCostLayer, on_delete=models.PROTECT, related_name='fifo_consumptions')
    outgoing_layer = models.ForeignKey(StockCostLayer, on_delete=models.PROTECT, related_name='fifo_allocations')
    quantity = models.DecimalField(max_digits=24, decimal_places=10)
    value_base = models.DecimalField(max_digits=24, decimal_places=8)

    class Meta(ScopedRecord.Meta):
        constraints = [tenant_key(),
            models.UniqueConstraint(fields=['outgoing_layer','lot_layer'],name='stock_fifo_allocation_once'),
            models.CheckConstraint(condition=Q(quantity__gt=0,value_base__gte=0),name='stock_fifo_allocation_positive'),
        ]
