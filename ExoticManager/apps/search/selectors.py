from dataclasses import dataclass

from django.db.models import CharField, F, Model, QuerySet, Value

from apps.bank_reconciliations.models import BankReconciliation
from apps.businesses.access import module_access
from apps.businesses.models import Business
from apps.credit_notes.models import CreditNote
from apps.customers.models import Customer
from apps.debit_notes.models import DebitNote
from apps.delivery_notes.models import DeliveryNote
from apps.goods_receipts.models import GoodsReceipt
from apps.inter_account_transfers.models import InterAccountTransfer
from apps.inventory_items.models import InventoryItem
from apps.inventory_kits.models import InventoryKit
from apps.inventory_locations.models import InventoryLocation
from apps.inventory_transfers.models import InventoryTransfer
from apps.inventory_write_offs.models import InventoryWriteOff
from apps.non_inventory_items.models import NonInventoryItem
from apps.production_orders.models import ProductionOrder
from apps.projects.models import Project
from apps.purchase_invoices.models import PurchaseInvoice
from apps.purchase_orders.models import PurchaseOrder
from apps.purchase_quotes.models import PurchaseQuote
from apps.sales_invoices.models import SalesInvoice
from apps.sales_orders.models import SalesOrder
from apps.sales_quotes.models import SalesQuote
from apps.suppliers.models import Supplier
from apps.users.models import User


@dataclass(frozen=True)
class Identifier:
    resource: str
    model: type[Model]
    field: str
    label: str


IDENTIFIERS = (
    Identifier("customers", Customer, "code", "name"),
    Identifier("suppliers", Supplier, "code", "name"),
    Identifier("projects", Project, "code", "name"),
    Identifier("inventory_locations", InventoryLocation, "code", "name"),
    Identifier("goods_receipts", GoodsReceipt, "reference", "description"),
    Identifier("delivery_notes", DeliveryNote, "reference", "description"),
    Identifier("inventory_write_offs", InventoryWriteOff, "reference", "description"),
    Identifier("inter_account_transfers", InterAccountTransfer, "reference", "description"),
    Identifier("bank_reconciliations", BankReconciliation, "reference", "description"),
    Identifier("inventory_transfers", InventoryTransfer, "reference", "description"),
    Identifier("inventory_items", InventoryItem, "item_code", "name"),
    Identifier("inventory_kits", InventoryKit, "item_code", "name"),
    Identifier("production_orders", ProductionOrder, "reference", "description"),
    Identifier("non_inventory_items", NonInventoryItem, "code", "name"),
    Identifier("sales_quotes", SalesQuote, "reference", "description"),
    Identifier("purchase_quotes", PurchaseQuote, "reference", "description"),
    Identifier("sales_orders", SalesOrder, "reference", "description"),
    Identifier("purchase_orders", PurchaseOrder, "reference", "description"),
    Identifier("sales_invoices", SalesInvoice, "reference", "description"),
    Identifier("credit_notes", CreditNote, "reference", "description"),
    Identifier("debit_notes", DebitNote, "reference", "description"),
    Identifier("purchase_invoices", PurchaseInvoice, "reference", "description"),
)


def exact_matches(user: User, business: Business, value: str, field: str | None = None) -> QuerySet:
    allowed = {grant.code for grant in module_access(user, business)}
    queries = [
        spec.model._default_manager.filter(business=business, **{f"{spec.field}__exact": value})
        .order_by()
        .annotate(
            resource=Value(spec.resource, output_field=CharField()),
            matched_field=Value(spec.field, output_field=CharField()),
            matched_value=F(spec.field),
            label=F(spec.label),
        )
        .values("id", "resource", "matched_field", "matched_value", "label")
        for spec in IDENTIFIERS
        if spec.resource in allowed and (field is None or field == spec.field)
    ]
    if not queries:
        return Customer.objects.none().values("id")
    return queries[0].union(*queries[1:], all=True).order_by("resource", "matched_value", "id")
