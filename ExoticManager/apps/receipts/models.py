from django.db import models

from apps.common.document_models import Allocation, CashDocument, CashLine


class Receipt(CashDocument):
    party = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.PROTECT)


class ReceiptLine(CashLine):
    document = models.ForeignKey(Receipt, on_delete=models.CASCADE, related_name="lines")


class ReceiptAllocation(Allocation):
    document = models.ForeignKey(Receipt, on_delete=models.CASCADE, related_name="allocations")
    invoice = models.ForeignKey(
        "sales_invoices.SalesInvoice", on_delete=models.PROTECT, related_name="allocations"
    )
