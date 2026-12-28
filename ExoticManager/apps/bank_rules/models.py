from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, VersionedNamedRecord, VersionedRecord, tenant_key
from apps.ledger.models import AccountRole


class Direction(models.TextChoices):
    RECEIPT = "receipt", "Recibo"
    PAYMENT = "payment", "Pago"


class AmountMatcher(models.TextChoices):
    ANY = "any", "Cualquier importe"
    EXACT = "exact", "Importe exacto"
    MORE_THAN = "more_than", "Mayor que"
    LESS_THAN = "less_than", "Menor que"


class AllocationMode(models.TextChoices):
    PERCENT = "percentage", "Porcentaje del restante"
    FIXED = "fixed", "Importe fijo"


class BankRule(VersionedNamedRecord):
    direction = models.CharField(max_length=8, choices=Direction.choices)
    bank_account = models.ForeignKey(
        "bank_and_cash_accounts.BankAccount", null=True, blank=True, on_delete=models.PROTECT
    )
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.PROTECT)
    supplier = models.ForeignKey("suppliers.Supplier", null=True, blank=True, on_delete=models.PROTECT)
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    other_contact = models.CharField(max_length=255, blank=True)
    conditions = models.JSONField(default=list)
    amount_matcher = models.CharField(max_length=10, choices=AmountMatcher.choices, default=AmountMatcher.ANY)
    amount = models.DecimalField(max_digits=24, decimal_places=8, default=0)
    priority = models.PositiveIntegerField(default=100)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        ordering = ["priority", "name", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["business", "name"], name="bank_rule_name_unique"),
            models.CheckConstraint(
                condition=Q(direction=Direction.RECEIPT, supplier__isnull=True)
                | Q(direction=Direction.PAYMENT, customer__isnull=True),
                name="bank_rule_party_direction",
            ),
            models.CheckConstraint(
                condition=Q(amount_matcher=AmountMatcher.ANY, amount=0)
                | Q(
                    amount_matcher__in=[
                        AmountMatcher.EXACT,
                        AmountMatcher.MORE_THAN,
                        AmountMatcher.LESS_THAN,
                    ],
                    amount__gt=0,
                ),
                name="bank_rule_match_amount",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.other_contact and (self.customer_id or self.supplier_id):
            raise ValidationError({"other_contact": "Seleccione un tercero o contacto libre."})
        if (
            not isinstance(self.conditions, list)
            or not self.conditions
            or len(self.conditions) > 20
            or any(
                not isinstance(term, str) or not term.strip() or len(term) > 255 for term in self.conditions
            )
        ):
            raise ValidationError({"conditions": "Ingrese entre una y veinte condiciones de texto."})


class BankRuleLine(ScopedRecord):
    rule = models.ForeignKey(BankRule, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    account = models.ForeignKey("ledger.Account", null=True, blank=True, on_delete=models.PROTECT)
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.PROTECT)
    description = models.CharField(max_length=255, blank=True)
    mode = models.CharField(max_length=10, choices=AllocationMode.choices, default=AllocationMode.PERCENT)
    amount = models.DecimalField(max_digits=24, decimal_places=8)

    class Meta(ScopedRecord.Meta):
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["rule", "position"], name="bank_rule_line_position"),
            models.CheckConstraint(
                condition=Q(amount__gt=0)
                & (Q(mode=AllocationMode.FIXED) | Q(mode=AllocationMode.PERCENT, amount__lte=100)),
                name="bank_rule_line_amount",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.account and self.account.role not in [AccountRole.GENERAL, AccountRole.TAX]:
            raise ValidationError({"account": "Seleccione una cuenta de imputación directa."})
        if self.account is None and (not (self.rule.customer_id or self.rule.supplier_id) or self.project_id):
            raise ValidationError("Un anticipo requiere un tercero y carece de proyecto directo.")


class BankStatementRow(VersionedRecord):
    bank_account = models.ForeignKey("bank_and_cash_accounts.BankAccount", on_delete=models.PROTECT)
    external_id = models.CharField(max_length=255)
    document_date = models.DateField()
    description = models.CharField(max_length=255, blank=True)
    amount = models.DecimalField(max_digits=24, decimal_places=8)
    rule = models.ForeignKey(BankRule, null=True, blank=True, on_delete=models.PROTECT)
    receipt = models.OneToOneField("receipts.Receipt", null=True, blank=True, on_delete=models.PROTECT)
    payment = models.OneToOneField("payments.Payment", null=True, blank=True, on_delete=models.PROTECT)

    class Meta(VersionedRecord.Meta):
        ordering = ["-document_date", "external_id", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(
                fields=["business", "bank_account", "external_id"], name="bank_statement_row_identity"
            ),
            models.CheckConstraint(
                condition=(Q(receipt__isnull=True, payment__isnull=True, rule__isnull=True) & ~Q(amount=0))
                | Q(amount__gt=0, receipt__isnull=False, payment__isnull=True, rule__isnull=False)
                | Q(amount__lt=0, receipt__isnull=True, payment__isnull=False, rule__isnull=False),
                name="bank_statement_application_state",
            ),
        ]
