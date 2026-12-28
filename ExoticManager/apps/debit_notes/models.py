from django.db import models

from apps.common.document_models import CommercialLine, NoteApplication, NoteDocument


class DebitNote(NoteDocument):
    party = models.ForeignKey("suppliers.Supplier", null=True, blank=True, on_delete=models.PROTECT)
    invoice = models.ForeignKey(
        "purchase_invoices.PurchaseInvoice",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="adjustment_notes",
    )


class DebitNoteLine(CommercialLine):
    return_invoice_line = models.ForeignKey("purchase_invoices.PurchaseInvoiceLine", null=True, blank=True, on_delete=models.PROTECT, related_name="return_lines")
    document = models.ForeignKey(DebitNote, on_delete=models.CASCADE, related_name="lines")


class DebitNoteApplication(NoteApplication):
    note = models.ForeignKey(DebitNote, on_delete=models.PROTECT, related_name="applications")
    invoice = models.ForeignKey("purchase_invoices.PurchaseInvoice", null=True, blank=True, on_delete=models.PROTECT, related_name="note_applications")
