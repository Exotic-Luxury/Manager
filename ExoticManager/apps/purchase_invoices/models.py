from django.db import models
from django.db.models import Q

from apps.common.document_models import CommercialLine, InvoiceDocument
from apps.common.models import ScopedRecord, tenant_key


class PurchaseInvoice(InvoiceDocument):
    party = models.ForeignKey("suppliers.Supplier", null=True, blank=True, on_delete=models.PROTECT)
    quote = models.ForeignKey(
        "purchase_quotes.PurchaseQuote", null=True, blank=True, on_delete=models.PROTECT, related_name="invoices"
    )
    purchase_order = models.ForeignKey(
        "purchase_orders.PurchaseOrder",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invoices",
    )

    @property
    def regular_lines(self) -> list["PurchaseInvoiceLine"]:
        return [line for line in self.lines.all() if line.landed_cost_for_id is None]

    @property
    def allocated_landed_costs(self) -> list["PurchaseInvoiceLine"]:
        return [line for line in self.lines.all() if line.landed_cost_for_id is not None]


class PurchaseLandedCost(ScopedRecord):
    document = models.ForeignKey(PurchaseInvoice, on_delete=models.CASCADE, related_name="landed_costs")
    position = models.PositiveIntegerField()
    description = models.CharField(max_length=255, blank=True)
    amount = models.DecimalField(max_digits=24, decimal_places=8)
    tax_code = models.ForeignKey("taxes.TaxCode", null=True, blank=True, on_delete=models.PROTECT)

    class Meta(ScopedRecord.Meta):
        ordering = ["position"]
        constraints = [tenant_key(), models.UniqueConstraint(fields=["document", "position"], name="purchase_landed_cost_position"),
                       models.CheckConstraint(condition=Q(amount__gt=0,position__gte=1),name="purchase_landed_cost_positive")]


class PurchaseInvoiceLine(CommercialLine):
    document = models.ForeignKey(PurchaseInvoice, on_delete=models.CASCADE, related_name="lines")
    purchase_order_line = models.ForeignKey(
        "purchase_orders.PurchaseOrderLine",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invoice_lines",
    )

    landed_cost = models.ForeignKey(PurchaseLandedCost, null=True, blank=True, on_delete=models.CASCADE, related_name="allocated_lines")
    landed_cost_for = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="landed_allocations")

    class Meta(CommercialLine.Meta):
        constraints = [*CommercialLine.Meta.constraints,
            models.CheckConstraint(condition=Q(landed_cost__isnull=True,landed_cost_for__isnull=True)|Q(landed_cost__isnull=False,landed_cost_for__isnull=False,inventory_item__isnull=True,non_inventory_item__isnull=True,purchase_order_line__isnull=True,quantity=1,discount_amount=0,discount_percent=0,unit_price__gt=0),name="purchase_landed_allocation_shape"),
            models.UniqueConstraint(fields=["landed_cost","landed_cost_for"],condition=Q(landed_cost__isnull=False),name="purchase_landed_allocation_unique"),
        ]
