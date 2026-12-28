from django.db import models

from apps.common.stock_invoice_links import StockInvoiceLink
from apps.common.stock_models import StockDocument, StockLine


class DeliveryNote(StockDocument):
    invoice = models.OneToOneField("sales_invoices.SalesInvoice", null=True, blank=True, on_delete=models.PROTECT, related_name="physical_document")
    party = models.ForeignKey("customers.Customer", on_delete=models.PROTECT)
    order = models.ForeignKey("sales_orders.SalesOrder", null=True, blank=True,
                              on_delete=models.PROTECT, related_name="stock_documents")


class DeliveryNoteLine(StockLine):
    invoice_line = models.OneToOneField("sales_invoices.SalesInvoiceLine", null=True, blank=True, on_delete=models.PROTECT, related_name="physical_line")
    document = models.ForeignKey(DeliveryNote, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey("sales_orders.SalesOrderLine", null=True, blank=True,
                                   on_delete=models.PROTECT, related_name="stock_lines")


class DeliveryNoteInvoiceLink(StockInvoiceLink):
    document = models.ForeignKey(DeliveryNote, on_delete=models.PROTECT, related_name="manual_invoice_links")
    invoice = models.ForeignKey("sales_invoices.SalesInvoice", on_delete=models.PROTECT, related_name="manual_stock_links")
