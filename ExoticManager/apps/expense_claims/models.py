from decimal import Decimal

from django.db import models
from django.db.models import Q

from apps.common.models import ScopedRecord, tenant_key
from apps.specialized.models import SpecializedDocument
from apps.specialized.party_models import Party, Settlement


class ExpenseClaimsPayer(Party):
    pass


class ExpenseClaim(SpecializedDocument):
    employee = models.ForeignKey(
        "employees.Employee", null=True, blank=True, on_delete=models.PROTECT, related_name="expense_claims"
    )
    payer = models.ForeignKey(
        ExpenseClaimsPayer, null=True, blank=True, on_delete=models.PROTECT, related_name="expense_claims"
    )
    payee = models.CharField(max_length=255, blank=True)
    amount_includes_tax = models.BooleanField(default=False)
    net_amount = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))

    class Meta(SpecializedDocument.Meta):
        constraints = [
            *SpecializedDocument.Meta.constraints,
            models.CheckConstraint(
                condition=Q(employee__isnull=False, payer__isnull=True)
                | Q(employee__isnull=True, payer__isnull=False),
                name="expense_claim_one_party",
            ),
            models.CheckConstraint(condition=Q(net_amount__gte=0), name="expense_claim_net_positive"),
        ]


class ExpenseClaimLine(ScopedRecord):
    document = models.ForeignKey(ExpenseClaim, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveIntegerField()
    description = models.CharField(max_length=255, blank=True)
    account = models.ForeignKey("ledger.Account", on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal(1))
    unit_price = models.DecimalField(max_digits=24, decimal_places=8)
    tax_code = models.ForeignKey("taxes.TaxCode", null=True, blank=True, on_delete=models.PROTECT)
    division = models.ForeignKey("divisions.Division", null=True, blank=True, on_delete=models.PROTECT)
    project = models.ForeignKey("projects.Project", null=True, blank=True, on_delete=models.PROTECT)

    class Meta(ScopedRecord.Meta):
        ordering = ["position"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["document", "position"], name="expense_claim_line_position"),
            models.CheckConstraint(
                condition=Q(quantity__gt=0, unit_price__gt=0), name="expense_claim_line_positive"
            ),
        ]


class ClaimReimbursement(Settlement):
    payer = models.ForeignKey(ExpenseClaimsPayer, on_delete=models.PROTECT, related_name="reimbursements")
