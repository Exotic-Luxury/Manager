from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db.models import F, Sum

from apps.ledger.models import AccountKind, PostingLine
from apps.projects.models import Project, ProjectBudget

ZERO = Decimal(0)


@dataclass(frozen=True)
class AccountPerformance:
    account_id: str
    code: str
    name: str
    kind: str
    amount_base: Decimal


@dataclass(frozen=True)
class ProjectPerformance:
    start_date: date | None
    end_date: date
    currency_code: str
    income_base: Decimal
    expenses_base: Decimal
    net_income_base: Decimal
    budget: ProjectBudget | None
    income_variance_base: Decimal | None
    expense_variance_base: Decimal | None
    net_variance_base: Decimal | None
    accounts: list[AccountPerformance]


def project_performance(project: Project, start_date: date | None, end_date: date) -> ProjectPerformance:
    lines = PostingLine.objects.filter(business=project.business, project=project, posting__is_finalized=True,
                                      posting__effective_date__lte=end_date,
                                      account__group__kind__in=(AccountKind.INCOME,AccountKind.EXPENSE))
    if start_date:
        lines = lines.filter(posting__effective_date__gte=start_date)
    grouped = lines.order_by().values("account_id", "account__code", "account__name", "account__group__kind").annotate(
        balance=Sum(F("debit_base")-F("credit_base"))).order_by("account__code", "account_id")
    accounts = [AccountPerformance(str(row["account_id"]),row["account__code"],row["account__name"],row["account__group__kind"],
                    -row["balance"] if row["account__group__kind"]==AccountKind.INCOME else row["balance"]) for row in grouped]
    income = sum((row.amount_base for row in accounts if row.kind==AccountKind.INCOME),ZERO)
    expenses = sum((row.amount_base for row in accounts if row.kind==AccountKind.EXPENSE),ZERO)
    budget = project.budgets.filter(start_date=start_date,end_date=end_date).first() if start_date else None
    income_variance = income-budget.planned_income_base if budget else None
    expense_variance = budget.planned_expenses_base-expenses if budget else None
    net_variance = income_variance+expense_variance if income_variance is not None and expense_variance is not None else None
    return ProjectPerformance(start_date,end_date,project.business.currency_code,income,expenses,income-expenses,budget,
                              income_variance,expense_variance,net_variance,accounts)
