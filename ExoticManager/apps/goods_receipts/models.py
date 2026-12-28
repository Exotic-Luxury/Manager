from django.db import models

from apps.common.stock_invoice_links import StockInvoiceLink
from apps.common.stock_models import StockDocument, StockLine


class GoodsReceipt(StockDocument):
    invoice = models.OneToOneField("purchase_invoices.PurchaseInvoice", null=True, blank=True, on_delete=models.PROTECT, related_name="physical_document")
    party = models.ForeignKey("suppliers.Supplier", on_delete=models.PROTECT)
    order = models.ForeignKey("purchase_orders.PurchaseOrder", null=True, blank=True,
                              on_delete=models.PROTECT, related_name="stock_documents")


class GoodsReceiptLine(StockLine):
    invoice_line = models.OneToOneField("purchase_invoices.PurchaseInvoiceLine", null=True, blank=True, on_delete=models.PROTECT, related_name="physical_line")
    document = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey("purchase_orders.PurchaseOrderLine", null=True, blank=True,
                                   on_delete=models.PROTECT, related_name="stock_lines")


class GoodsReceiptInvoiceLink(StockInvoiceLink):
    document = models.ForeignKey(GoodsReceipt, on_delete=models.PROTECT, related_name="manual_invoice_links")
    invoice = models.ForeignKey("purchase_invoices.PurchaseInvoice", on_delete=models.PROTECT, related_name="manual_stock_links")
