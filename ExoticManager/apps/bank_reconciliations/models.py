from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.document_models import DocumentStatus
from apps.common.models import ScopedRecord, VersionedRecord, tenant_key
from apps.common.money import quantize_amount


class BankReconciliation(VersionedRecord):
    reference = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True)
    bank_account = models.ForeignKey("bank_and_cash_accounts.BankAccount", on_delete=models.PROTECT)
    statement_date = models.DateField()
    statement_balance = models.DecimalField(max_digits=32, decimal_places=8)
    book_balance = models.DecimalField(max_digits=32, decimal_places=8, default=Decimal(0))
    cleared_balance = models.DecimalField(max_digits=32, decimal_places=8, default=Decimal(0))
    pending_deposits = models.DecimalField(max_digits=32, decimal_places=8, default=Decimal(0))
    pending_withdrawals = models.DecimalField(max_digits=32, decimal_places=8, default=Decimal(0))
    status = models.CharField(max_length=12, choices=DocumentStatus.choices, default=DocumentStatus.DRAFT)

    class Meta(VersionedRecord.Meta):
        ordering = ["-statement_date", "reference", "id"]
        indexes = [models.Index(fields=["business", "reference"], name="bank_reconciliation_ref_idx")]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "bank_account", "statement_date"],
                condition=Q(status="posted"),
                name="bank_reconciliation_unique_cutoff",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["draft", "posted", "reversed"]), name="bank_reconciliation_status"
            ),
            models.CheckConstraint(
                condition=Q(pending_deposits__gte=0, pending_withdrawals__gte=0),
                name="bank_reconciliation_pending_positive",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if not self.reference.strip():
            raise ValidationError({"reference": "Ingrese una referencia."})
        if not self.statement_balance.is_finite() or self.statement_balance != quantize_amount(
            self.statement_balance, self.bank_account.currency.currency.decimal_places
        ):
            raise ValidationError("El saldo debe respetar la precisión monetaria del banco.")
        if not self._state.adding:
            previous = BankReconciliation.objects.get(pk=self.pk)
            if previous.status != DocumentStatus.DRAFT:
                raise ValidationError("Solo puede editar borradores.")
            if previous.lines.exists() and (
                previous.bank_account_id != self.bank_account_id
                or previous.statement_date != self.statement_date
            ):
                raise ValidationError(
                    "Desmarque los movimientos seleccionados antes de cambiar el banco o la fecha."
                )

    def __str__(self) -> str:
        return self.reference


class ReconciliationLine(ScopedRecord):
    document = models.ForeignKey(BankReconciliation, on_delete=models.CASCADE, related_name="lines")
    posting_line = models.ForeignKey("ledger.PostingLine", on_delete=models.PROTECT)
    is_cleared = models.BooleanField(default=True)

    class Meta(ScopedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["document", "posting_line"], name="bank_reconciliation_line_once"
            ),
        ]
