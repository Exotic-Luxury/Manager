from django.db import models

from apps.common.document_models import Allocation, CashDocument, CashLine


class Payment(CashDocument):
    party = models.ForeignKey("suppliers.Supplier", null=True, blank=True, on_delete=models.PROTECT)


class PaymentLine(CashLine):
    document = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="lines")


class PaymentAllocation(Allocation):
    document = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="allocations")
    invoice = models.ForeignKey(
        "purchase_invoices.PurchaseInvoice", on_delete=models.PROTECT, related_name="allocations"
    )
