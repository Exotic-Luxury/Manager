from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, VersionedRecord, tenant_key
from apps.ledger.models import positive_side


class OpeningBalanceImport(VersionedRecord):
    effective_date = models.DateField()
    description = models.CharField(max_length=255, blank=True)
    source = models.OneToOneField("ledger.AccountingSource", on_delete=models.PROTECT, null=True)
    reference = models.CharField(max_length=80, blank=True)
    stock_finalized = models.BooleanField(default=False)
    stock_reversal_date = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business"], name="one_opening_balance_per_business"),
        ]


class OpeningBalanceLine(ScopedRecord):
    opening_balance = models.ForeignKey(OpeningBalanceImport, on_delete=models.PROTECT, related_name="lines")
    account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT)
    currency = models.ForeignKey("currencies.BusinessCurrency", on_delete=models.PROTECT)
    debit = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    credit = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    description = models.CharField(max_length=255, blank=True)
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["opening_balance", "position"], name="opening_line_position"),
            models.CheckConstraint(condition=positive_side("debit", "credit"), name="opening_line_one_side"),
            models.CheckConstraint(condition=Q(position__gte=1), name="opening_line_position_positive"),
        ]


class OpeningInventoryItem(ScopedRecord):
    opening_balance = models.ForeignKey(OpeningBalanceImport, on_delete=models.PROTECT, related_name="inventory_items")
    inventory_item = models.ForeignKey("inventory_items.InventoryItem", on_delete=models.PROTECT)
    inventory_account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT)
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    owned_quantity = models.DecimalField(max_digits=24, decimal_places=10)
    value_base = models.DecimalField(max_digits=24, decimal_places=8)

    class Meta(ScopedRecord.Meta):
        ordering = ["inventory_item__name", "id"]
        constraints = [
            tenant_key(), models.UniqueConstraint(fields=["opening_balance", "inventory_item"], name="opening_inventory_one_item"),
            models.CheckConstraint(condition=Q(owned_quantity__gte=0,value_base__gte=0)&(~Q(owned_quantity=0)|Q(value_base=0)), name="opening_inventory_valid"),
        ]


class OpeningInventoryLocation(ScopedRecord):
    opening_item = models.ForeignKey(OpeningInventoryItem, on_delete=models.PROTECT, related_name="locations")
    location = models.ForeignKey("inventory_locations.InventoryLocation", on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=24, decimal_places=10)

    class Meta(ScopedRecord.Meta):
        ordering = ["location__name", "id"]
        constraints = [tenant_key(), models.UniqueConstraint(fields=["opening_item", "location"], name="opening_inventory_one_location"),
                       models.CheckConstraint(condition=Q(quantity__gt=0), name="opening_inventory_location_positive")]


class OpeningInventoryCommitment(ScopedRecord):
    opening_item = models.ForeignKey(OpeningInventoryItem, on_delete=models.PROTECT, related_name="commitments")
    supplier = models.ForeignKey("suppliers.Supplier", null=True, blank=True, on_delete=models.PROTECT)
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=24, decimal_places=10)

    class Meta(ScopedRecord.Meta):
        ordering = ["id"]
        constraints = [tenant_key(),
            models.CheckConstraint(condition=Q(quantity__gt=0)&(Q(customer__isnull=True,supplier__isnull=False)|Q(customer__isnull=False,supplier__isnull=True)), name="opening_inventory_commitment_valid"),
            models.UniqueConstraint(fields=["opening_item","supplier"],condition=Q(supplier__isnull=False),name="opening_inventory_supplier_once"),
            models.UniqueConstraint(fields=["opening_item","customer"],condition=Q(customer__isnull=False),name="opening_inventory_customer_once"),
        ]
