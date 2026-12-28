from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

from apps.common.models import ScopedRecord, VersionedNamedRecord, VersionedRecord, tenant_key


class DocumentResource(models.TextChoices):
    SALES_QUOTE = "sales_quotes", "Cotización de venta"
    PURCHASE_QUOTE = "purchase_quotes", "Cotización de compra"
    SALES_ORDER = "sales_orders", "Orden de venta"
    PURCHASE_ORDER = "purchase_orders", "Orden de compra"
    SALES_INVOICE = "sales_invoices", "Factura de venta"
    PURCHASE_INVOICE = "purchase_invoices", "Factura de compra"
    CREDIT_NOTE = "credit_notes", "Nota de crédito"
    DEBIT_NOTE = "debit_notes", "Nota de débito"
    PAYMENT = "payments", "Pago"
    RECEIPT = "receipts", "Recibo"
    GOODS_RECEIPT = "goods_receipts", "Recepción de mercancía"
    DELIVERY_NOTE = "delivery_notes", "Entrega de mercancía"
    INVENTORY_TRANSFER = "inventory_transfers", "Traslado de inventario"
    INVENTORY_WRITE_OFF = "inventory_write_offs", "Baja de inventario"
    JOURNAL_ENTRY = "journal_entries", "Asiento contable"
    INTER_ACCOUNT_TRANSFER = "inter_account_transfers", "Transferencia entre cuentas"


class DocumentTemplate(VersionedNamedRecord):
    resource = models.CharField(max_length=40, choices=DocumentResource.choices)
    title = models.CharField(max_length=120, blank=True)
    header = models.TextField(blank=True, max_length=4000)
    accent_color = models.CharField(
        max_length=7, default="#E3C922", validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$")]
    )
    is_active = models.BooleanField(default=True)
    legacy_markup = models.TextField(blank=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "resource", "name"], name="document_template_name_unique"
            ),
        ]


class DocumentFooter(VersionedNamedRecord):
    resource = models.CharField(max_length=40, choices=DocumentResource.choices)
    content = models.TextField(max_length=12000, blank=True)
    is_active = models.BooleanField(default=True)
    legacy_markup = models.TextField(blank=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "resource", "name"], name="document_footer_name_unique"
            ),
        ]


class DocumentPresentation(VersionedRecord):
    resource = models.CharField(max_length=40, choices=DocumentResource.choices)
    document_id = models.UUIDField()
    template = models.ForeignKey(DocumentTemplate, null=True, blank=True, on_delete=models.PROTECT)

    class Meta(VersionedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "resource", "document_id"], name="document_presentation_unique"
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.template and self.template.resource != self.resource:
            raise ValidationError({"template": "La presentación debe corresponder al tipo de documento."})


class PresentationFooter(ScopedRecord):
    presentation = models.ForeignKey(DocumentPresentation, on_delete=models.CASCADE, related_name="footers")
    footer = models.ForeignKey(DocumentFooter, on_delete=models.PROTECT)
    position = models.PositiveSmallIntegerField()
    resource = models.CharField(max_length=40, choices=DocumentResource.choices)

    class Meta(ScopedRecord.Meta):
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["presentation", "footer"], name="presentation_footer_once"),
            models.UniqueConstraint(fields=["presentation", "position"], name="presentation_footer_position"),
        ]
