from uuid import UUID

from django.apps import apps
from django.db.models import Model
from django.http import Http404

from apps.businesses.access import require_module
from apps.businesses.models import Business
from apps.document_templates.models import DocumentResource
from apps.users.models import User

MODELS: dict[str, str] = {
    DocumentResource.SALES_QUOTE: "sales_quotes.SalesQuote",
    DocumentResource.PURCHASE_QUOTE: "purchase_quotes.PurchaseQuote",
    DocumentResource.SALES_ORDER: "sales_orders.SalesOrder",
    DocumentResource.PURCHASE_ORDER: "purchase_orders.PurchaseOrder",
    DocumentResource.SALES_INVOICE: "sales_invoices.SalesInvoice",
    DocumentResource.PURCHASE_INVOICE: "purchase_invoices.PurchaseInvoice",
    DocumentResource.CREDIT_NOTE: "credit_notes.CreditNote",
    DocumentResource.DEBIT_NOTE: "debit_notes.DebitNote",
    DocumentResource.PAYMENT: "payments.Payment",
    DocumentResource.RECEIPT: "receipts.Receipt",
    DocumentResource.GOODS_RECEIPT: "goods_receipts.GoodsReceipt",
    DocumentResource.DELIVERY_NOTE: "delivery_notes.DeliveryNote",
    DocumentResource.INVENTORY_TRANSFER: "inventory_transfers.InventoryTransfer",
    DocumentResource.INVENTORY_WRITE_OFF: "inventory_write_offs.InventoryWriteOff",
    DocumentResource.JOURNAL_ENTRY: "journal_entries.JournalEntry",
    DocumentResource.INTER_ACCOUNT_TRANSFER: "inter_account_transfers.InterAccountTransfer",
}


def document_for(
    business: Business, actor: User, resource: str, document_id: UUID, *, write: bool = False
) -> Model:
    require_module(actor, business, resource, write=write)
    label = MODELS.get(resource)
    if not label:
        raise Http404
    document = apps.get_model(label)._default_manager.filter(pk=document_id, business=business).first()
    if document is None:
        raise Http404
    return document
