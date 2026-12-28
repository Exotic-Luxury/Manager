from django.db import models

from apps.common.models import VersionedRecord, tenant_key


class BusinessSettings(VersionedRecord):
    legal_name = models.CharField(max_length=255, blank=True)
    billing_address = models.TextField(blank=True)
    locale = models.CharField(max_length=12, default="es-CO")
    timezone = models.CharField(max_length=64, default="America/Bogota")

    exchange_difference_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT
    )

    reverse_charge_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    def clean(self) -> None:
        super().clean()
        from django.core.exceptions import ValidationError

        from apps.ledger.models import AccountKind, AccountRole

        account = self.exchange_difference_account
        if account and (
            account.role != AccountRole.GENERAL
            or account.group.kind not in (AccountKind.INCOME, AccountKind.EXPENSE)
            or not account.is_active
        ):
            raise ValidationError(
                {"exchange_difference_account": "Seleccione una cuenta activa de ingreso o gasto."}
            )
        if self.reverse_charge_account and (
            self.reverse_charge_account.role != AccountRole.TAX or not self.reverse_charge_account.is_active
        ):
            raise ValidationError({"reverse_charge_account": "Seleccione una cuenta de impuestos activa."})

    class Meta:
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business"], name="one_business_settings"),
        ]
