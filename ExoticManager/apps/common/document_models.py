from decimal import Decimal

from django.db import models
from django.db.models import F, Q

from apps.common.models import ScopedRecord, VersionedRecord, tenant_key


class DocumentStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    ISSUED = "issued", "Emitido"
    CANCELLED = "cancelled", "Cancelado"
    POSTED = "posted", "Contabilizado"
    REVERSED = "reversed", "Revertido"


class Document(VersionedRecord):
    reference = models.CharField(max_length=255, blank=True)
    description = models.CharField(max_length=255, blank=True)
    document_date = models.DateField(null=True, blank=True)
    currency = models.ForeignKey(
        "currencies.BusinessCurrency", null=True, blank=True, on_delete=models.PROTECT
    )
    status = models.CharField(max_length=12, choices=DocumentStatus.choices, default=DocumentStatus.DRAFT)
    party_name = models.CharField(max_length=255, blank=True)
    party_tax_identifier = models.CharField(max_length=80, blank=True)
    billing_address = models.TextField(blank=True)
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    total = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))

    class Meta(VersionedRecord.Meta):
        abstract = True
        ordering = ["reference", "id"]
        indexes = [models.Index(fields=["business", "reference"], name="%(app_label)s_ref_idx")]

    def __str__(self) -> str:
        return self.reference or str(self.pk)


class CommercialDocument(Document):
    amount_includes_tax = models.BooleanField(default=False)
    subtotal = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    tax_total = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    withholding_percent = models.DecimalField(max_digits=12, decimal_places=6, default=Decimal(0))
    withholding_amount = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    withholding_total = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    withholding_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta(Document.Meta):
        abstract = True
        constraints = [
            tenant_key(),
            models.CheckConstraint(
                condition=Q(subtotal__gte=0, total__gte=0), name="%(app_label)s_positive_total"
            ),
        ]


class AccountingDocument(Document):
    source = models.OneToOneField("ledger.AccountingSource", null=True, blank=True, on_delete=models.PROTECT)
    posted_at = models.DateTimeField(null=True, blank=True)
    control_account = models.ForeignKey("ledger.Account", null=True, blank=True, on_delete=models.PROTECT)
    total_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    exchange_rate = models.DecimalField(max_digits=24, decimal_places=12, default=Decimal(1))

    class Meta(Document.Meta):
        abstract = True
        constraints = [
            tenant_key(),
            models.CheckConstraint(
                condition=(
                    Q(status="draft", source__isnull=True, posted_at__isnull=True)
                    | Q(status__in=["posted", "reversed"], source__isnull=False, posted_at__isnull=False)
                ),
                name="%(app_label)s_accounting_status",
            ),
            models.CheckConstraint(
                condition=Q(total__gte=0, total_base__gte=0, exchange_rate__gt=0),
                name="%(app_label)s_accounting_amounts",
            ),
        ]


class CommercialAccountingDocument(AccountingDocument):
    amount_includes_tax = models.BooleanField(default=False)
    subtotal = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    tax_total = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    withholding_percent = models.DecimalField(max_digits=12, decimal_places=6, default=Decimal(0))
    withholding_amount = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    withholding_total = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    withholding_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta(AccountingDocument.Meta):
        abstract = True


class InvoiceDocument(CommercialAccountingDocument):
    physical_location = models.ForeignKey("inventory_locations.InventoryLocation", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    due_date = models.DateField(null=True, blank=True)

    class Meta(CommercialAccountingDocument.Meta):
        abstract = True
        constraints = [
            *CommercialAccountingDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(due_date__gte=F("document_date")) | Q(due_date__isnull=True),
                name="%(app_label)s_due_date",
            ),
        ]


class NoteDocument(CommercialAccountingDocument):
    physical_location = models.ForeignKey("inventory_locations.InventoryLocation", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    applied_amount = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    applied_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    unallocated_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    exchange_difference_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    exchange_difference_account = models.ForeignKey("ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta(CommercialAccountingDocument.Meta):
        abstract = True
        constraints = [
            *CommercialAccountingDocument.Meta.constraints,
            models.CheckConstraint(condition=Q(applied_amount__gte=0, applied_amount__lte=F("total"), applied_base__gte=0,
                                              unallocated_base__gte=0), name="%(app_label)s_applied_values"),
            models.CheckConstraint(condition=Q(status="draft", applied_amount=0, applied_base=0, unallocated_base=0,
                                                exchange_difference_base=0, exchange_difference_account__isnull=True) |
              Q(status__in=["posted", "reversed"], total__gt=0, total_base__gt=0), name="%(app_label)s_posted_values"),
        ]


class NoteApplication(ScopedRecord):
    bank_account = models.ForeignKey("bank_and_cash_accounts.BankAccount", null=True, blank=True, on_delete=models.PROTECT)
    source = models.OneToOneField("ledger.AccountingSource", null=True, blank=True, on_delete=models.PROTECT)
    effective_date = models.DateField()
    description = models.CharField(max_length=255, blank=True)
    amount = models.DecimalField(max_digits=24, decimal_places=8)
    note_base = models.DecimalField(max_digits=24, decimal_places=8)
    settlement_amount = models.DecimalField(max_digits=24, decimal_places=8)
    settlement_base = models.DecimalField(max_digits=24, decimal_places=8)
    exchange_difference_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    exchange_difference_account = models.ForeignKey("ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    reversal_date = models.DateField(null=True, blank=True)
    reversal_reason = models.CharField(max_length=255, blank=True)

    class Meta(ScopedRecord.Meta):
        abstract = True
        ordering = ["-effective_date", "id"]
        constraints = [tenant_key(),
            models.CheckConstraint(condition=Q(amount__gt=0,note_base__gt=0,settlement_amount__gt=0,settlement_base__gt=0),name="%(app_label)s_application_amounts"),
            models.CheckConstraint(condition=Q(invoice__isnull=False,bank_account__isnull=True)|Q(invoice__isnull=True,bank_account__isnull=False),name="%(app_label)s_application_destination"),
            models.CheckConstraint(condition=Q(reversal_date__isnull=True,reversal_reason="")|(Q(reversal_date__gte=F("effective_date"))&~Q(reversal_reason="")),name="%(app_label)s_application_reversal"),
        ]


class CommercialLine(ScopedRecord):
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.PROTECT)
    position = models.PositiveIntegerField()
    inventory_item = models.ForeignKey(
        "inventory_items.InventoryItem", null=True, blank=True, on_delete=models.PROTECT
    )
    non_inventory_item = models.ForeignKey(
        "non_inventory_items.NonInventoryItem", null=True, blank=True, on_delete=models.PROTECT
    )
    account = models.ForeignKey("ledger.Account", null=True, blank=True, on_delete=models.PROTECT)
    tax_code = models.ForeignKey("taxes.TaxCode", null=True, blank=True, on_delete=models.PROTECT)
    tax_rate = models.ForeignKey("taxes.TaxRate", null=True, blank=True, on_delete=models.PROTECT)
    item_code = models.CharField(max_length=255, blank=True)
    description = models.CharField(max_length=255, blank=True)
    quantity = models.DecimalField(max_digits=24, decimal_places=10)
    unit_price = models.DecimalField(max_digits=24, decimal_places=10)
    discount_percent = models.DecimalField(max_digits=12, decimal_places=6, default=Decimal(0))
    discount_amount = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    subtotal = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    tax_total = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    total = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    tax_detail = models.JSONField(default=dict, blank=True)

    class Meta(ScopedRecord.Meta):
        abstract = True
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["document", "position"], name="%(app_label)s_line_position"),
            models.CheckConstraint(
                condition=(Q(inventory_item__isnull=True) | Q(non_inventory_item__isnull=True))
                & Q(
                    position__gte=1,
                    quantity__gt=0,
                    unit_price__gte=0,
                    discount_percent__gte=0,
                    discount_percent__lte=100,
                    discount_amount__gte=0,
                    subtotal__gte=0,
                    total__gte=0,
                )
                & (Q(discount_percent=0) | Q(discount_amount=0)),
                name="%(app_label)s_commercial_line_values",
            ),
        ]


class CashDocument(AccountingDocument):
    bank_account = models.ForeignKey(
        "bank_and_cash_accounts.BankAccount", null=True, blank=True, on_delete=models.PROTECT
    )
    advance_from = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="applications"
    )
    advance_amount = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    advance_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    applied_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    exchange_difference_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    exchange_difference_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))

    class Meta(AccountingDocument.Meta):
        abstract = True
        constraints = [
            *AccountingDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(advance_amount__gte=0, advance_base__gte=0, applied_base__gte=0),
                name="%(app_label)s_advance_amounts",
            ),
            models.CheckConstraint(
                condition=Q(bank_account__isnull=True) | Q(advance_from__isnull=True),
                name="%(app_label)s_one_cash_origin",
            ),
        ]


class CashLine(ScopedRecord):
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.PROTECT)
    position = models.PositiveIntegerField()
    account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT)
    description = models.CharField(max_length=255, blank=True)
    amount = models.DecimalField(max_digits=24, decimal_places=8)

    class Meta(ScopedRecord.Meta):
        abstract = True
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["document", "position"], name="%(app_label)s_cash_line_position"),
            models.CheckConstraint(
                condition=Q(position__gte=1, amount__gt=0), name="%(app_label)s_cash_line_amount"
            ),
        ]


class Allocation(ScopedRecord):
    amount = models.DecimalField(max_digits=24, decimal_places=8)
    invoice_amount = models.DecimalField(max_digits=24, decimal_places=8)
    base_amount = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))

    class Meta(ScopedRecord.Meta):
        abstract = True
        ordering = ["id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["document", "invoice"], name="%(app_label)s_invoice_once"),
            models.CheckConstraint(
                condition=Q(amount__gt=0, invoice_amount__gt=0, base_amount__gte=0),
                name="%(app_label)s_allocation_amount",
            ),
        ]
