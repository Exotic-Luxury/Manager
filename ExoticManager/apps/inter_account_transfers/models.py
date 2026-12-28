from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.common.document_models import DocumentStatus
from apps.common.models import VersionedRecord, tenant_key
from apps.common.money import quantize_amount


class InterAccountTransfer(VersionedRecord):
    reference = models.CharField(max_length=255, blank=True)
    description = models.CharField(max_length=255, blank=True)
    document_date = models.DateField()
    from_bank = models.ForeignKey(
        "bank_and_cash_accounts.BankAccount", on_delete=models.PROTECT, related_name="+"
    )
    to_bank = models.ForeignKey(
        "bank_and_cash_accounts.BankAccount", on_delete=models.PROTECT, related_name="+"
    )
    sent_amount = models.DecimalField(max_digits=24, decimal_places=8)
    received_amount = models.DecimalField(max_digits=24, decimal_places=8)
    sent_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    received_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    exchange_difference_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT
    )
    source = models.OneToOneField("ledger.AccountingSource", null=True, blank=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=DocumentStatus.choices, default=DocumentStatus.DRAFT)

    class Meta(VersionedRecord.Meta):
        ordering = ["-document_date", "reference", "id"]
        indexes = [models.Index(fields=["business", "reference"], name="bank_transfer_ref_idx")]
        constraints = [
            tenant_key(),
            models.CheckConstraint(condition=~Q(from_bank=F("to_bank")), name="bank_transfer_distinct_banks"),
            models.CheckConstraint(
                condition=Q(sent_amount__gt=0, received_amount__gt=0), name="bank_transfer_positive_amounts"
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status="draft",
                        source__isnull=True,
                        sent_base=0,
                        received_base=0,
                        exchange_difference_account__isnull=True,
                    )
                    | Q(
                        status__in=["posted", "reversed"],
                        source__isnull=False,
                        sent_base__gt=0,
                        received_base__gt=0,
                    )
                ),
                name="bank_transfer_status",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.from_bank_id == self.to_bank_id:
            raise ValidationError("Seleccione dos cuentas distintas.")
        for amount, bank in ((self.sent_amount, self.from_bank), (self.received_amount, self.to_bank)):
            if (
                not amount.is_finite()
                or amount <= 0
                or amount != quantize_amount(amount, bank.currency.currency.decimal_places)
            ):
                raise ValidationError(
                    "Los importes deben ser positivos y respetar la precisión de cada moneda."
                )
        if (
            self.from_bank.currency_id == self.to_bank.currency_id
            and self.sent_amount != self.received_amount
        ):
            raise ValidationError("Los importes de una transferencia en la misma moneda deben coincidir.")
        if (
            not self._state.adding
            and InterAccountTransfer.objects.filter(pk=self.pk).exclude(status=DocumentStatus.DRAFT).exists()
        ):
            raise ValidationError("Solo puede editar borradores.")

    def __str__(self) -> str:
        return self.reference or str(self.pk)
