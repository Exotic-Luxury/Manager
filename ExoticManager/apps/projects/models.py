from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.common.models import VersionedNamedRecord, VersionedRecord, tenant_key
from apps.common.money import quantize_amount


class Project(VersionedNamedRecord):
    code = models.CharField(max_length=32, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta(VersionedNamedRecord.Meta):
        constraints = [tenant_key(), models.UniqueConstraint(fields=["business", "code"], condition=~Q(code=""),
                                                               name="project_unique_code")]
        indexes = [models.Index(fields=["business", "code"], name="projects_business_code_idx")]


class ProjectBudget(VersionedRecord):
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="budgets")
    start_date = models.DateField()
    end_date = models.DateField()
    planned_income_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    planned_expenses_base = models.DecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    description = models.CharField(max_length=255, blank=True)

    class Meta(VersionedRecord.Meta):
        ordering = ["-start_date", "id"]
        constraints = [
            tenant_key(),
            models.UniqueConstraint(fields=["project", "start_date", "end_date"], name="project_budget_unique_period"),
            models.CheckConstraint(condition=Q(start_date__lte=F("end_date"), planned_income_base__gte=0, planned_expenses_base__gte=0),
                                   name="project_budget_valid"),
        ]

    def clean(self) -> None:
        from apps.currencies.models import Currency

        super().clean()
        precision = Currency.objects.get(code=self.business.currency_code).decimal_places
        if any(quantize_amount(value,precision)!=value for value in (self.planned_income_base,self.planned_expenses_base)):
            raise ValidationError("El presupuesto debe respetar la precisión de la moneda base.")
