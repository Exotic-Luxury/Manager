from django.db import models

from apps.common.document_models import CommercialLine, InvoiceDocument


class SalesInvoice(InvoiceDocument):
    party = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.PROTECT)
    quote = models.ForeignKey(
        "sales_quotes.SalesQuote", null=True, blank=True, on_delete=models.PROTECT, related_name="invoices"
    )
    sales_order = models.ForeignKey(
        "sales_orders.SalesOrder", null=True, blank=True, on_delete=models.PROTECT, related_name="invoices"
    )


class SalesInvoiceLine(CommercialLine):
    document = models.ForeignKey(SalesInvoice, on_delete=models.CASCADE, related_name="lines")
    sales_order_line = models.ForeignKey(
        "sales_orders.SalesOrderLine", null=True, blank=True, on_delete=models.PROTECT, related_name="invoice_lines"
    )
