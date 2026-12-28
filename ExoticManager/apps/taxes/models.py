from decimal import Decimal

from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, VersionedNamedRecord, VersionedRecord, tenant_key


class TaxCode(VersionedNamedRecord):
    code = models.CharField(max_length=32)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "code"], name="tax_code_unique"),
        ]


class TaxMode(models.TextChoices):
    ZERO = "zero", "Exento"
    STANDARD = "standard", "Porcentaje"
    TOTAL = "total", "Importe íntegro como impuesto"


class TaxRate(VersionedRecord):
    tax_code = models.ForeignKey(TaxCode, on_delete=models.PROTECT, related_name="rates")
    effective_date = models.DateField()
    mode = models.CharField(max_length=12, choices=TaxMode.choices, default=TaxMode.STANDARD)
    reverse_charge = models.BooleanField(default=False)
    is_finalized = models.BooleanField(default=False)

    class Meta:
        ordering = ["-effective_date", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "tax_code", "effective_date"], name="tax_rate_unique_date"
            ),
        ]


class TaxComponent(ScopedRecord):
    rate = models.ForeignKey(TaxRate, on_delete=models.PROTECT, related_name="components")
    name = models.CharField(max_length=120)
    percentage = models.DecimalField(max_digits=12, decimal_places=6)
    account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, null=True, blank=True)
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["rate", "position"], name="tax_component_position"),
            models.CheckConstraint(
                condition=Q(percentage__gte=Decimal("-100"), percentage__lte=Decimal("1000")),
                name="tax_component_percentage",
            ),
            models.CheckConstraint(
                condition=Q(percentage=0) | Q(account__isnull=False), name="tax_component_account"
            ),
        ]
