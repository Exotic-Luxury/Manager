from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

from apps.common.models import VersionedNamedRecord, VersionedRecord, tenant_key


class FieldResource(models.TextChoices):
    CUSTOMERS = "customers", "Clientes"
    SUPPLIERS = "suppliers", "Proveedores"
    INVENTORY = "inventory_items", "Productos de inventario"
    NON_INVENTORY = "non_inventory_items", "Productos y servicios"
    TAXES = "taxes", "Impuestos"

    PROJECTS = "projects", "Proyectos"
    DIVISIONS = "divisions", "Divisiones"
    LOCATIONS = "inventory_locations", "Almacenes"
    BANKS = "bank_and_cash_accounts", "Bancos y caja"
    SALES_QUOTES = "sales_quotes", "Cotizaciones de venta"
    PURCHASE_QUOTES = "purchase_quotes", "Cotizaciones de compra"
    SALES_ORDERS = "sales_orders", "Órdenes de venta"
    PURCHASE_ORDERS = "purchase_orders", "Órdenes de compra"
    SALES_INVOICES = "sales_invoices", "Facturas de venta"
    PURCHASE_INVOICES = "purchase_invoices", "Facturas de compra"
    CREDIT_NOTES = "credit_notes", "Notas de crédito"
    DEBIT_NOTES = "debit_notes", "Notas de débito"
    RECEIPTS = "receipts", "Recibos"
    PAYMENTS = "payments", "Pagos"
    GOODS_RECEIPTS = "goods_receipts", "Recepciones de mercancía"
    DELIVERY_NOTES = "delivery_notes", "Notas de entrega"
    INVENTORY_TRANSFERS = "inventory_transfers", "Traslados de inventario"
    INVENTORY_WRITE_OFFS = "inventory_write_offs", "Bajas de inventario"
    INTER_ACCOUNT_TRANSFERS = "inter_account_transfers", "Transferencias entre cuentas"
    BANK_RECONCILIATIONS = "bank_reconciliations", "Conciliaciones bancarias"
    JOURNAL_ENTRIES = "journal_entries", "Asientos contables"
    SALES_QUOTE_LINES = "sales_quote_lines", "Líneas de cotización de venta"
    PURCHASE_QUOTE_LINES = "purchase_quote_lines", "Líneas de cotización de compra"
    SALES_ORDER_LINES = "sales_order_lines", "Líneas de orden de venta"
    PURCHASE_ORDER_LINES = "purchase_order_lines", "Líneas de orden de compra"
    SALES_INVOICE_LINES = "sales_invoice_lines", "Líneas de factura de venta"
    PURCHASE_INVOICE_LINES = "purchase_invoice_lines", "Líneas de factura de compra"
    CREDIT_NOTE_LINES = "credit_note_lines", "Líneas de nota de crédito"
    DEBIT_NOTE_LINES = "debit_note_lines", "Líneas de nota de débito"
    RECEIPT_LINES = "receipt_lines", "Líneas de recibo"
    PAYMENT_LINES = "payment_lines", "Líneas de pago"
    GOODS_RECEIPT_LINES = "goods_receipt_lines", "Líneas de recepción"
    DELIVERY_NOTE_LINES = "delivery_note_lines", "Líneas de entrega"
    INVENTORY_TRANSFER_LINES = "inventory_transfer_lines", "Líneas de traslado"
    INVENTORY_WRITE_OFF_LINES = "inventory_write_off_lines", "Líneas de baja de inventario"
    JOURNAL_ENTRY_LINES = "journal_entry_lines", "Partidas de asiento"

    EMPLOYEES = "employees", "Empleados"
    FIXED_ASSETS = "fixed_assets", "Activos fijos"
    INTANGIBLE_ASSETS = "intangible_assets", "Activos intangibles"
    INVESTMENTS = "investments", "Inversiones"
    CAPITAL_ACCOUNTS = "capital_accounts", "Cuentas de capital"
    SPECIAL_ACCOUNTS = "special_accounts", "Cuentas especiales"
    INVENTORY_KITS = "inventory_kits", "Kits de inventario"
    PRODUCTION_ORDERS = "production_orders", "Órdenes de producción"
    PAYSLIPS = "payslips", "Nóminas"
    EXPENSE_CLAIMS = "expense_claims", "Reclamaciones de gastos"
    DEPRECIATION_ENTRIES = "depreciation_entries", "Depreciaciones"
    AMORTIZATION_ENTRIES = "amortization_entries", "Amortizaciones"
    BILLABLE_TIME = "billable_time", "Tiempo facturable"
    WITHHOLDING_RECEIPTS = "withholding_tax_receipts", "Recibos de retención"
    FOLDERS = "folders", "Carpetas"
    EXPENSE_CLAIM_LINES = "expense_claim_lines", "Partidas de reclamación de gastos"
    DEPRECIATION_LINES = "depreciation_lines", "Partidas de depreciación"
    AMORTIZATION_LINES = "amortization_lines", "Partidas de amortización"


class FieldType(models.TextChoices):
    TEXT = "text", "Texto"
    PARAGRAPH = "paragraph", "Párrafo"
    QR_CODE = "qr_code", "Código QR"
    IMAGE = "image", "Imagen"
    NUMBER = "number", "Número"
    DATE = "date", "Fecha"
    CHECKBOX = "checkbox", "Casilla"
    SELECT = "select", "Selección"
    MULTI_SELECT = "multi_select", "Selección múltiple"


TARGETS: dict[str, str] = {
    FieldResource.CUSTOMERS: "customer",
    FieldResource.SUPPLIERS: "supplier",
    FieldResource.INVENTORY: "inventory_item",
    FieldResource.NON_INVENTORY: "non_inventory_item",
    FieldResource.TAXES: "tax_code",
}


class CustomFieldDefinition(VersionedNamedRecord):
    code = models.CharField(max_length=64, validators=[RegexValidator(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")])
    resource = models.CharField(max_length=32, choices=FieldResource.choices)
    field_type = models.CharField(max_length=16, choices=FieldType.choices)
    options = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    description = models.TextField(blank=True, max_length=2000)
    position = models.IntegerField(default=0)
    display_on_view = models.BooleanField(default=False)
    show_at_top = models.BooleanField(default=False)
    exclude_from_copying = models.BooleanField(default=False)
    locked_for_manual_editing = models.BooleanField(default=False)

    class Meta(VersionedNamedRecord.Meta):
        ordering = ["position", "name", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "resource", "code"], name="custom_field_unique_code"),
        ]

    def clean(self) -> None:
        super().clean()
        if not isinstance(self.options, list) or any(
            not isinstance(v, str) or not v.strip() for v in self.options
        ):
            raise ValidationError({"options": "Las opciones deben ser textos no vacíos."})
        if len(set(self.options)) != len(self.options):
            raise ValidationError({"options": "Las opciones deben ser únicas."})
        if self.field_type in (FieldType.SELECT, FieldType.MULTI_SELECT):
            if not self.options:
                raise ValidationError({"options": "Defina por lo menos una opción."})
        elif self.options:
            raise ValidationError({"options": "El tipo de campo no admite opciones."})
        if not self._state.adding:
            old = CustomFieldDefinition.objects.get(pk=self.pk)
            if (old.values.exists() or old.extended_values.exists()) and (
                old.resource != self.resource
                or old.field_type != self.field_type
                or not set(old.options).issubset(self.options)
            ):
                raise ValidationError("La definición tiene datos existentes incompatibles con el cambio.")


class CustomFieldValue(VersionedRecord):
    definition = models.ForeignKey(CustomFieldDefinition, on_delete=models.PROTECT, related_name="values")
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.CASCADE)
    supplier = models.ForeignKey("suppliers.Supplier", null=True, blank=True, on_delete=models.CASCADE)
    inventory_item = models.ForeignKey(
        "inventory_items.InventoryItem", null=True, blank=True, on_delete=models.CASCADE
    )
    non_inventory_item = models.ForeignKey(
        "non_inventory_items.NonInventoryItem", null=True, blank=True, on_delete=models.CASCADE
    )
    tax_code = models.ForeignKey("taxes.TaxCode", null=True, blank=True, on_delete=models.CASCADE)
    value = models.JSONField()

    class Meta:
        constraints = [
            tenant_key(),
            models.CheckConstraint(
                condition=(
                    Q(
                        customer__isnull=False,
                        supplier__isnull=True,
                        inventory_item__isnull=True,
                        non_inventory_item__isnull=True,
                        tax_code__isnull=True,
                    )
                    | Q(
                        customer__isnull=True,
                        supplier__isnull=False,
                        inventory_item__isnull=True,
                        non_inventory_item__isnull=True,
                        tax_code__isnull=True,
                    )
                    | Q(
                        customer__isnull=True,
                        supplier__isnull=True,
                        inventory_item__isnull=False,
                        non_inventory_item__isnull=True,
                        tax_code__isnull=True,
                    )
                    | Q(
                        customer__isnull=True,
                        supplier__isnull=True,
                        inventory_item__isnull=True,
                        non_inventory_item__isnull=False,
                        tax_code__isnull=True,
                    )
                    | Q(
                        customer__isnull=True,
                        supplier__isnull=True,
                        inventory_item__isnull=True,
                        non_inventory_item__isnull=True,
                        tax_code__isnull=False,
                    )
                ),
                name="custom_value_single_target",
            ),
            models.UniqueConstraint(
                fields=[
                    "definition",
                    "customer",
                    "supplier",
                    "inventory_item",
                    "non_inventory_item",
                    "tax_code",
                ],
                nulls_distinct=False,
                name="custom_value_unique_target",
            ),
        ]


class ExtendedFieldRecord(VersionedRecord):
    resource = models.CharField(max_length=32, choices=FieldResource.choices)
    record_id = models.UUIDField()

    class Meta(VersionedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "resource", "record_id"], name="extended_custom_record_unique"
            ),
        ]


class ExtendedFieldValue(VersionedRecord):
    record = models.ForeignKey(ExtendedFieldRecord, on_delete=models.CASCADE, related_name="values")
    definition = models.ForeignKey(
        CustomFieldDefinition, on_delete=models.PROTECT, related_name="extended_values"
    )
    value = models.JSONField()

    class Meta(VersionedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["record", "definition"], name="extended_custom_value_unique"),
        ]
