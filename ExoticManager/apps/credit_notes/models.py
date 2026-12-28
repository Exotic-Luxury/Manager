from django.db import models

from apps.common.document_models import CommercialLine, NoteApplication, NoteDocument


class CreditNote(NoteDocument):
    party = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.PROTECT)
    invoice = models.ForeignKey(
        "sales_invoices.SalesInvoice",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="adjustment_notes",
    )


class CreditNoteLine(CommercialLine):
    return_invoice_line = models.ForeignKey("sales_invoices.SalesInvoiceLine", null=True, blank=True, on_delete=models.PROTECT, related_name="return_lines")
    document = models.ForeignKey(CreditNote, on_delete=models.CASCADE, related_name="lines")


class CreditNoteApplication(NoteApplication):
    note = models.ForeignKey(CreditNote, on_delete=models.PROTECT, related_name="applications")
    invoice = models.ForeignKey("sales_invoices.SalesInvoice", null=True, blank=True, on_delete=models.PROTECT, related_name="note_applications")
