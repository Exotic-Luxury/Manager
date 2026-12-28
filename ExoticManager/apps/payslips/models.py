from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.common.models import ScopedRecord, VersionedNamedRecord, tenant_key
from apps.ledger.models import AccountKind, AccountRole
from apps.specialized.models import SpecializedDocument


class PayrollKind(models.TextChoices):
    EARNING = "earning", "Devengo"
    DEDUCTION = "deduction", "Deducción"
    CONTRIBUTION = "contribution", "Aporte patronal"


class PayslipItem(VersionedNamedRecord):
    kind = models.CharField(max_length=16, choices=PayrollKind.choices)
    expense_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    liability_account = models.ForeignKey(
        "ledger.Account", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "kind", "name"], name="payslip_item_unique"),
            models.CheckConstraint(
                condition=Q(kind="earning", expense_account__isnull=False, liability_account__isnull=True)
                | Q(kind="deduction", expense_account__isnull=True, liability_account__isnull=False)
                | Q(kind="contribution", expense_account__isnull=False, liability_account__isnull=False),
                name="payslip_item_account_shape",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        for account, nature, field in [
            (self.expense_account, AccountKind.EXPENSE, "expense_account"),
            (self.liability_account, AccountKind.LIABILITY, "liability_account"),
        ]:
            if account and (
                not account.is_active or account.role != AccountRole.GENERAL or account.group.kind != nature
            ):
                raise ValidationError(
                    {field: "Seleccione una cuenta general activa de naturaleza apropiada."}
                )
        if not self._state.adding and self.lines.exclude(document__status="draft").exists():
            old = PayslipItem.objects.get(pk=self.pk)
            if (old.kind, old.expense_account_id, old.liability_account_id) != (
                self.kind,
                self.expense_account_id,
                self.liability_account_id,
            ):
                raise ValidationError("Conserve las cuentas históricas del concepto de nómina.")


class Payslip(SpecializedDocument):
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="payslips")
    period_start = models.DateField()
    period_end = models.DateField()
    earnings = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    deductions = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    contributions = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    net_amount = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))

    class Meta(SpecializedDocument.Meta):
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(period_start__lte=F("period_end")), name="payslip_period_order"
            ),
            models.CheckConstraint(
                condition=Q(earnings__gte=0, deductions__gte=0, contributions__gte=0, net_amount__gte=0)
                & Q(net_amount=F("earnings") - F("deductions")),
                name="payslip_total_consistent",
            ),
        ]


class PayslipLine(ScopedRecord):
    document = models.ForeignKey(Payslip, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(PayslipItem, on_delete=models.PROTECT, related_name="lines")
    position = models.PositiveIntegerField()
    description = models.CharField(max_length=255, blank=True)
    quantity = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal(1))
    unit_price = models.DecimalField(max_digits=24, decimal_places=8)
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.PROTECT)

    class Meta(ScopedRecord.Meta):
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["document", "position"], name="payslip_line_position"),
            models.CheckConstraint(
                condition=Q(quantity__gt=0, unit_price__gt=0), name="payslip_line_positive"
            ),
        ]
