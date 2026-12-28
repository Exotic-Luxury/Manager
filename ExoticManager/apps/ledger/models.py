from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.common.models import ScopedRecord, VersionedNamedRecord, VersionedRecord, tenant_key


class AccountKind(models.TextChoices):
    ASSET = "asset", "Activo"
    LIABILITY = "liability", "Pasivo"
    EQUITY = "equity", "Patrimonio"
    INCOME = "income", "Ingreso"
    EXPENSE = "expense", "Gasto"


class AccountGroup(VersionedNamedRecord):
    code = models.CharField(max_length=32)
    kind = models.CharField(max_length=12, choices=AccountKind.choices)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "code"], name="account_group_unique_code"),
        ]

    def clean(self) -> None:
        super().clean()
        parent = self.parent
        visited = {self.pk}
        while parent:
            if parent.pk in visited:
                raise ValidationError({"parent": "La jerarquía de grupos contiene un ciclo."})
            if parent.kind != self.kind:
                raise ValidationError({"parent": "El grupo padre debe tener la misma naturaleza."})
            visited.add(parent.pk)
            parent = parent.parent
        if not self._state.adding:
            old = AccountGroup.objects.get(pk=self.pk)
            if self.kind != old.kind and (old.children.exists() or old.accounts.exists()):
                raise ValidationError({"kind": "El grupo tiene cuentas o subgrupos asociados."})
            if (self.kind != old.kind or self.parent_id != old.parent_id) and PostingLine.objects.filter(
                business=self.business
            ).exists():
                raise ValidationError("La clasificación de grupos se conserva después de contabilizar.")


class AccountRole(models.TextChoices):
    GENERAL = "general", "General"
    BANK_CASH = "bank_cash", "Banco o caja"
    RECEIVABLE = "receivable", "Cuenta por cobrar"
    PAYABLE = "payable", "Cuenta por pagar"
    TAX = "tax", "Impuestos"
    INVENTORY = "inventory", "Inventario"


class Account(VersionedNamedRecord):
    code = models.CharField(max_length=32)
    group = models.ForeignKey(AccountGroup, on_delete=models.PROTECT, related_name="accounts")
    role = models.CharField(max_length=16, choices=AccountRole.choices, default=AccountRole.GENERAL)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        ordering = ["code", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "code"], name="account_unique_code"),
        ]

    def clean(self) -> None:
        super().clean()
        required: dict[str, str] = {
            AccountRole.BANK_CASH: AccountKind.ASSET,
            AccountRole.RECEIVABLE: AccountKind.ASSET,
            AccountRole.PAYABLE: AccountKind.LIABILITY,
            AccountRole.INVENTORY: AccountKind.ASSET,
        }
        if self.role in required and self.group.kind != required[self.role]:
            raise ValidationError({"role": "El tipo de cuenta no corresponde a la naturaleza del grupo."})
        if self.role == AccountRole.TAX and self.group.kind not in (AccountKind.ASSET, AccountKind.LIABILITY):
            raise ValidationError({"role": "Los impuestos deben vincularse a cuentas de activo o pasivo."})
        if not self._state.adding:
            old = Account.objects.get(pk=self.pk)
            if (old.code != self.code or old.group_id != self.group_id or old.role != self.role) and (
                old.posting_lines.exists()
            ):
                raise ValidationError(
                    "El código, grupo y función de una cuenta contabilizada son inmutables."
                )


class PeriodStatus(models.TextChoices):
    OPEN = "open", "Abierto"
    CLOSED = "closed", "Cerrado"


class AccountingPeriod(VersionedNamedRecord):
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=8, choices=PeriodStatus.choices, default=PeriodStatus.OPEN)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)

    class Meta(VersionedNamedRecord.Meta):
        ordering = ["start_date", "id"]
        constraints = [
            tenant_key(),
            models.CheckConstraint(condition=Q(end_date__gte=F("start_date")), name="period_ordered_dates"),
            models.CheckConstraint(
                condition=(
                    Q(status="open", closed_at__isnull=True, closed_by__isnull=True)
                    | Q(status="closed", closed_at__isnull=False, closed_by__isnull=False)
                ),
                name="period_closed_metadata",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.start_date > self.end_date:
            raise ValidationError({"end_date": "La fecha final precede a la inicial."})
        if (
            AccountingPeriod.objects.filter(
                business=self.business, start_date__lte=self.end_date, end_date__gte=self.start_date
            )
            .exclude(pk=self.pk)
            .exists()
        ):
            raise ValidationError("Los períodos contables no pueden solaparse.")
        if not self._state.adding:
            old = AccountingPeriod.objects.get(pk=self.pk)
            if old.status == PeriodStatus.CLOSED:
                raise ValidationError("El período está cerrado.")
            if (old.start_date != self.start_date or old.end_date != self.end_date) and old.postings.exists():
                raise ValidationError("Las fechas de un período contabilizado son inmutables.")


class SourceKind(models.TextChoices):
    JOURNAL_ENTRY = "journal_entry", "Asiento contable"
    OPENING_BALANCE = "opening_balance", "Saldo inicial"
    SALES_INVOICE = "sales_invoice", "Factura de venta"
    PURCHASE_INVOICE = "purchase_invoice", "Factura de compra"
    PAYMENT = "payment", "Pago"
    RECEIPT = "receipt", "Recibo"
    INVENTORY_COST = "inventory_cost", "Costo de ventas"
    INVENTORY_WRITE_OFF = "inventory_write_off", "Baja de inventario"
    INVENTORY_ADJUSTMENT = "inventory_adjustment", "Ajuste del valor de inventario"
    INVENTORY_CREDIT_RETURN = "inventory_credit_return", "Costo de devolución de venta"
    INTER_ACCOUNT_TRANSFER = "inter_account_transfer", "Transferencia entre cuentas"
    CREDIT_NOTE = "credit_note", "Nota de crédito"
    DEBIT_NOTE = "debit_note", "Nota de débito"
    CREDIT_NOTE_APPLICATION = "credit_note_application", "Aplicación de nota de crédito"
    DEBIT_NOTE_APPLICATION = "debit_note_application", "Aplicación de nota de débito"
    FIXED_ASSET_ACQUISITION = "fixed_asset_acquisition", "Adquisición de activo fijo"
    FIXED_ASSET_DISPOSAL = "fixed_asset_disposal", "Baja de activo fijo"
    INTANGIBLE_ASSET_ACQUISITION = "intangible_asset_acquisition", "Adquisición de intangible"
    INTANGIBLE_ASSET_DISPOSAL = "intangible_asset_disposal", "Baja de intangible"
    DEPRECIATION_ENTRY = "depreciation_entry", "Depreciación"
    AMORTIZATION_ENTRY = "amortization_entry", "Amortización"
    PAYSLIP = "payslip", "Nómina"
    LATE_PAYMENT_FEE = "late_payment_fee", "Recargo por mora"
    BILLABLE_TIME = "billable_time", "Tiempo facturable"
    BILLABLE_TIME_SETTLEMENT = "billable_time_settlement", "Liquidación de tiempo"
    WITHHOLDING_TAX_RECEIPT = "withholding_tax_receipt", "Recibo de retención"
    INVESTMENT_TRANSACTION = "investment_transaction", "Movimiento de inversión"
    INVESTMENT_VALUATION = "investment_valuation", "Valoración de inversión"
    CAPITAL_TRANSACTION = "capital_transaction", "Movimiento de capital"
    SPECIAL_ACCOUNT_TRANSACTION = "special_account_transaction", "Movimiento de cuenta especial"
    PRODUCTION_ORDER = "production_order", "Orden de producción"
    EXPENSE_CLAIM = "expense_claim", "Reclamación de gastos"
    EMPLOYEE_SETTLEMENT = "employee_settlement", "Pago de empleado"
    EXPENSE_CLAIM_REIMBURSEMENT = "expense_claim_reimbursement", "Reembolso de gastos"


class SequenceKind(models.TextChoices):
    JOURNAL_ENTRY = "journal_entry", "Asiento contable"
    OPENING_BALANCE = "opening_balance", "Saldo inicial"
    SALES_INVOICE = "sales_invoice", "Factura de venta"
    PURCHASE_INVOICE = "purchase_invoice", "Factura de compra"
    PAYMENT = "payment", "Pago"
    RECEIPT = "receipt", "Recibo"
    INVENTORY_COST = "inventory_cost", "Costo de ventas"
    INVENTORY_WRITE_OFF = "inventory_write_off", "Baja de inventario"
    INVENTORY_ADJUSTMENT = "inventory_adjustment", "Ajuste del valor de inventario"
    INVENTORY_CREDIT_RETURN = "inventory_credit_return", "Costo de devolución de venta"
    INTER_ACCOUNT_TRANSFER = "inter_account_transfer", "Transferencia entre cuentas"
    CREDIT_NOTE = "credit_note", "Nota de crédito"
    DEBIT_NOTE = "debit_note", "Nota de débito"
    CREDIT_NOTE_APPLICATION = "credit_note_application", "Aplicación de nota de crédito"
    DEBIT_NOTE_APPLICATION = "debit_note_application", "Aplicación de nota de débito"
    FIXED_ASSET_ACQUISITION = "fixed_asset_acquisition", "Adquisición de activo fijo"
    FIXED_ASSET_DISPOSAL = "fixed_asset_disposal", "Baja de activo fijo"
    INTANGIBLE_ASSET_ACQUISITION = "intangible_asset_acquisition", "Adquisición de intangible"
    INTANGIBLE_ASSET_DISPOSAL = "intangible_asset_disposal", "Baja de intangible"
    DEPRECIATION_ENTRY = "depreciation_entry", "Depreciación"
    AMORTIZATION_ENTRY = "amortization_entry", "Amortización"
    PAYSLIP = "payslip", "Nómina"
    LATE_PAYMENT_FEE = "late_payment_fee", "Recargo por mora"
    BILLABLE_TIME = "billable_time", "Tiempo facturable"
    BILLABLE_TIME_SETTLEMENT = "billable_time_settlement", "Liquidación de tiempo"
    WITHHOLDING_TAX_RECEIPT = "withholding_tax_receipt", "Recibo de retención"
    INVESTMENT_TRANSACTION = "investment_transaction", "Movimiento de inversión"
    INVESTMENT_VALUATION = "investment_valuation", "Valoración de inversión"
    CAPITAL_TRANSACTION = "capital_transaction", "Movimiento de capital"
    SPECIAL_ACCOUNT_TRANSACTION = "special_account_transaction", "Movimiento de cuenta especial"
    PRODUCTION_ORDER = "production_order", "Orden de producción"
    EXPENSE_CLAIM = "expense_claim", "Reclamación de gastos"
    EMPLOYEE_SETTLEMENT = "employee_settlement", "Pago de empleado"
    EXPENSE_CLAIM_REIMBURSEMENT = "expense_claim_reimbursement", "Reembolso de gastos"
    PURCHASE_ORDER = "purchase_order", "Orden de compra"
    SALES_ORDER = "sales_order", "Orden de venta"
    SALES_QUOTE = "sales_quote", "Cotización de venta"
    PURCHASE_QUOTE = "purchase_quote", "Cotización de compra"
    REVERSAL = "reversal", "Reverso"


class DocumentSequence(VersionedRecord):
    kind = models.CharField(max_length=32, choices=SequenceKind.choices)
    prefix = models.CharField(max_length=16)
    width = models.PositiveSmallIntegerField(default=6)
    next_value = models.PositiveBigIntegerField(default=1)

    class Meta:
        ordering = ["kind"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "kind"], name="sequence_unique_kind"),
            models.UniqueConstraint(fields=["business", "prefix"], name="sequence_unique_prefix"),
            models.CheckConstraint(
                condition=Q(width__gte=1, width__lte=12, next_value__gte=1), name="sequence_bounds"
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not self.prefix or self.prefix[-1] != "-":
            raise ValidationError({"prefix": "El prefijo debe terminar en un guion."})
        if not self._state.adding:
            old = DocumentSequence.objects.get(pk=self.pk)
            if self.kind != old.kind or self.next_value < old.next_value:
                raise ValidationError("La clase de secuencia y los números ya consumidos son inmutables.")
            if old.next_value > 1 and (self.prefix != old.prefix or self.width != old.width):
                raise ValidationError("El formato de una secuencia utilizada es inmutable.")


class AccountingSource(ScopedRecord):
    kind = models.CharField(max_length=32, choices=SourceKind.choices)
    document_id = models.UUIDField()

    class Meta:
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "kind", "document_id"], name="accounting_source_unique"
            ),
        ]


class Posting(ScopedRecord):
    source = models.ForeignKey(AccountingSource, on_delete=models.PROTECT, related_name="postings")
    period = models.ForeignKey(AccountingPeriod, on_delete=models.PROTECT, related_name="postings")
    base_currency = models.ForeignKey("currencies.BusinessCurrency", on_delete=models.PROTECT)
    base_decimal_places = models.PositiveSmallIntegerField()
    reference = models.CharField(max_length=80)
    effective_date = models.DateField()
    description = models.CharField(max_length=255, blank=True)
    reversal_of = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversal"
    )
    is_finalized = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["effective_date", "reference", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "reference"], name="posting_unique_reference"),
            models.UniqueConstraint(
                fields=["source"], condition=Q(reversal_of__isnull=True), name="one_original_posting"
            ),
            models.CheckConstraint(condition=Q(base_decimal_places__lte=8), name="posting_precision"),
        ]
        indexes = [
            models.Index(fields=["business", "effective_date"], name="posting_business_date_idx"),
            models.Index(
                fields=["business", "effective_date", "reference", "id"],
                condition=Q(is_finalized=True), name="posting_business_order_idx",
            ),
        ]


def positive_side(debit: str, credit: str) -> Q:
    return Q(**{f"{debit}__gt": 0, credit: 0}) | Q(**{debit: 0, f"{credit}__gt": 0})


class PostingLine(ScopedRecord):
    posting = models.ForeignKey(Posting, on_delete=models.PROTECT, related_name="lines")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="posting_lines")
    currency = models.ForeignKey("currencies.BusinessCurrency", on_delete=models.PROTECT)
    currency_decimal_places = models.PositiveSmallIntegerField()
    rate_source = models.ForeignKey(
        "currencies.ExchangeRate", null=True, blank=True, on_delete=models.PROTECT
    )
    exchange_rate = models.DecimalField(max_digits=24, decimal_places=12)
    debit = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    credit = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    debit_base = models.DecimalField(max_digits=24, decimal_places=8)
    credit_base = models.DecimalField(max_digits=24, decimal_places=8)
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.PROTECT)
    description = models.CharField(max_length=255, blank=True)
    position = models.PositiveIntegerField()
    source_line_id = models.UUIDField()
    account_code = models.CharField(max_length=32)
    account_name = models.CharField(max_length=255)

    class Meta:
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["posting", "position"], name="posting_line_position"),
            models.UniqueConstraint(fields=["posting", "source_line_id"], name="posting_line_source_unique"),
            models.CheckConstraint(condition=positive_side("debit", "credit"), name="posting_line_one_side"),
            models.CheckConstraint(
                condition=positive_side("debit_base", "credit_base"), name="posting_line_base_side"
            ),
            models.CheckConstraint(
                condition=(
                    (Q(debit__gt=0, debit_base__gt=0) | Q(credit__gt=0, credit_base__gt=0))
                    & Q(exchange_rate__gt=0, currency_decimal_places__lte=8, position__gte=1)
                ),
                name="posting_line_conversion_side",
            ),
        ]
        indexes = [models.Index(fields=["business", "account"], name="posting_line_account_idx"), models.Index(fields=["business", "project"], name="posting_line_project_idx")]
