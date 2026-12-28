from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

from apps.common.models import VersionedRecord, tenant_key


class Currency(models.Model):
    code = models.CharField(primary_key=True, max_length=3, validators=[RegexValidator(r"^[A-Z]{3}$")])
    name = models.CharField(max_length=80)
    decimal_places = models.PositiveSmallIntegerField(default=2)

    class Meta:
        ordering = ["code"]
        verbose_name_plural = "currencies"
        constraints = [models.CheckConstraint(condition=Q(decimal_places__lte=8), name="currency_precision")]

    def __str__(self) -> str:
        return self.code


class BusinessCurrency(VersionedRecord):
    currency = models.ForeignKey(Currency, on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["currency_id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "currency"], name="unique_business_currency"),
        ]

    @property
    def is_base(self) -> bool:
        return self.currency_id == self.business.currency_code

    def clean(self) -> None:
        super().clean()
        if self.is_base and not self.is_active:
            raise ValidationError({"is_active": "La moneda base debe estar activa."})
        if not self._state.adding:
            old = BusinessCurrency.objects.get(pk=self.pk)
            if old.currency_id != self.currency_id:
                raise ValidationError({"currency": "La moneda de un registro existente es inmutable."})


class ExchangeRate(VersionedRecord):
    currency = models.ForeignKey(BusinessCurrency, on_delete=models.PROTECT)
    effective_date = models.DateField()
    rate_to_base = models.DecimalField(max_digits=24, decimal_places=12)

    class Meta:
        ordering = ["-effective_date", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "currency", "effective_date"], name="unique_exchange_date"
            ),
            models.CheckConstraint(condition=Q(rate_to_base__gt=Decimal("0")), name="exchange_rate_positive"),
        ]

    def clean(self) -> None:
        super().clean()
        if self.currency.is_base:
            raise ValidationError({"currency": "La moneda base utiliza una tasa de uno."})
        if not self.rate_to_base.is_finite() or self.rate_to_base <= 0:
            raise ValidationError({"rate_to_base": "La tasa debe ser positiva y finita."})
