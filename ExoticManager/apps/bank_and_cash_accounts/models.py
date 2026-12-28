from django.core.exceptions import ValidationError
from django.db import models

from apps.common.models import VersionedNamedRecord, tenant_key
from apps.ledger.models import AccountRole


class BankAccountType(models.TextChoices):
    BANK = "bank", "Banco"
    CASH = "cash", "Caja"


class BankAccount(VersionedNamedRecord):
    code = models.CharField(max_length=32)
    account = models.OneToOneField("ledger.Account", on_delete=models.PROTECT, related_name="bank_account")
    currency = models.ForeignKey("currencies.BusinessCurrency", on_delete=models.PROTECT)
    account_type = models.CharField(
        max_length=8, choices=BankAccountType.choices, default=BankAccountType.BANK
    )
    bank_name = models.CharField(max_length=120, blank=True)
    account_number = models.CharField(max_length=64, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "code"], name="bank_account_unique_code"),
        ]

    def clean(self) -> None:
        super().clean()
        if self.account.role != AccountRole.BANK_CASH:
            raise ValidationError({"account": "Seleccione una cuenta contable de banco o caja."})
        if self.account.posting_lines.exclude(currency_id=self.currency_id).exists():
            raise ValidationError({"currency": "La cuenta contable contiene movimientos en otra moneda."})
        if not self._state.adding:
            old = BankAccount.objects.get(pk=self.pk)
            if (
                old.account_id != self.account_id or old.currency_id != self.currency_id
            ) and (old.account.posting_lines.exists() or old.bankreconciliation_set.exclude(status="draft").exists()):
                raise ValidationError(
                    "La cuenta contable y moneda de un banco con movimientos o conciliaciones son inmutables."
                )
