"""Import and reconcile employee clearing, payroll and expense claims."""

from typing import Any

from apps.divisions.models import Division
from apps.employees.models import Employee
from apps.expense_claims.models import ExpenseClaim, ExpenseClaimLine, ExpenseClaimsPayer
from apps.expense_claims.services import post_claim
from apps.ledger.models import PostingLine
from apps.legacy_import.catalogs import CatalogLoader, day, persisted
from apps.legacy_import.dataset import MigrationError, amount
from apps.payslips.models import Payslip, PayslipItem, PayslipLine
from apps.payslips.services import post_payslip
from apps.projects.models import Project
from apps.specialized.models import DimensionAllocation
from apps.taxes.models import TaxCode

PARTY_TYPES: dict[str, Any] = {"employee": Employee, "expense_claims_payer": ExpenseClaimsPayer}
PAYROLL_ITEMS = {
    "payslip_earnings_item": "earning",
    "payslip_deduction_item": "deduction",
    "payslip_contribution_item": "contribution",
}
PAYROLL_DOCUMENTS = {"payslip", "expense_claim"}


class PayrollLoader(CatalogLoader):
    def load_catalogs(self) -> None:
        self.restore_mappings()
        for row in self.of_type(*PARTY_TYPES):
            model = PARTY_TYPES[row.source_type]
            data = self.data(row)
            account_type = (
                "balance_sheet_employee_clearing_account"
                if model is Employee
                else "balance_sheet_expense_claims_account"
            )
            default = next(
                (key for key, value in self.account_info.items() if value["type"] == account_type), None
            )
            account = self.accounts.get(data.get("control_account") or default or "")
            if account is None:
                raise MigrationError("Cuenta histórica de control del acreedor inaccesible.")
            extra = (
                {"address": data.get("address") or "", "email": data.get("email") or ""}
                if model is Employee
                else {}
            )
            self.link(
                row,
                persisted(
                    model,
                    id=self.destination_id(model, str(row.source_object_id)),
                    business=self.business,
                    name=data["name"],
                    code=data.get("code") or "",
                    currency=self.currency(data.get("currency")),
                    control_account=account,
                    division=self.ref(data.get("division"), Division),
                    is_active=not data.get("inactive"),
                    **extra,
                ),
            )
        for row in self.of_type(*PAYROLL_ITEMS):
            data = self.data(row)
            self.link(
                row,
                persisted(
                    PayslipItem,
                    id=self.destination_id(PayslipItem, str(row.source_object_id)),
                    business=self.business,
                    name=data["name"],
                    kind=PAYROLL_ITEMS[row.source_type],
                    expense_account=self.accounts.get(data.get("expense_account") or ""),
                    liability_account=self.accounts.get(
                        data.get("liability_account") or data.get("account") or ""
                    ),
                    is_active=not data.get("inactive"),
                ),
            )

    def load_document(self, row) -> None:
        data = self.data(row)
        key = str(row.source_object_id)
        fields = {
            "business": self.business,
            "document_date": day(data["date"]),
            "reference": data.get("reference") or "",
            "description": data.get("description") or "",
        }
        if row.source_type == "payslip":
            employee = self.ref(data.get("employee"), Employee)
            if employee is None:
                raise MigrationError("Nómina histórica sin empleado.")
            doc = persisted(
                Payslip,
                id=self.destination_id(Payslip, key),
                employee=employee,
                period_start=day(data.get("totals_period_start") or data["date"]),
                period_end=day(data["date"]),
                **fields,
            )
            position = 0
            for name, price in [
                ("earnings", "unit_price"),
                ("deductions", "deduction_amount"),
                ("contributions", "contribution_amount"),
            ]:
                for line in data.get(name) or []:
                    value = amount(line.get(price))
                    if not value:
                        continue
                    position += 1
                    item = self.ref(line.get("item"), PayslipItem)
                    if item is None:
                        raise MigrationError("Nómina histórica sin concepto de pago.")
                    persisted(
                        PayslipLine,
                        business=self.business,
                        document=doc,
                        position=position,
                        item=item,
                        description=line.get("description") or "",
                        quantity=amount(line["units"]) if line.get("units") is not None else 1,
                        unit_price=value,
                        division=self.ref(line.get("division"), Division),
                        project=self.ref(line.get("project"), Project),
                    )
            post_payslip(doc, self.actor, "payslip")
        else:
            mapping = self.rows.get(data.get("paid_by") or "")
            employee = (
                self.ref(data.get("paid_by"), Employee)
                if mapping and mapping.source_type == "employee"
                else None
            )
            payer = (
                self.ref(data.get("paid_by"), ExpenseClaimsPayer)
                if mapping and mapping.source_type == "expense_claims_payer"
                else None
            )
            party = employee or payer
            if party is None or self.currency(data.get("currency")).pk != party.currency_id:
                raise MigrationError("La reclamación histórica requiere un acreedor y moneda compatibles.")
            claim = persisted(
                ExpenseClaim,
                id=self.destination_id(ExpenseClaim, key),
                employee=employee,
                payer=payer,
                payee=data.get("payee") or "",
                amount_includes_tax=data.get("amounts_include_tax", False),
                **fields,
            )
            for position, line in enumerate(data.get("lines") or [], 1):
                account = self.accounts.get(line.get("account"))
                if (
                    account is None
                    or line.get("item")
                    or any(
                        line.get(name)
                        for name in (
                            "capital_account",
                            "employee",
                            "fixed_asset",
                            "intangible_asset",
                            "special_account",
                            "billable_expense_customer",
                            "accounts_receivable_customer",
                            "accounts_payable_supplier",
                            "withholding_tax_payable_supplier",
                        )
                    )
                ):
                    raise MigrationError("Partida histórica de reclamación requiere otro submayor.")
                persisted(
                    ExpenseClaimLine,
                    business=self.business,
                    document=claim,
                    position=position,
                    account=account,
                    description=line.get("line_description") or "",
                    quantity=amount(line["qty"]) if line.get("qty") is not None else 1,
                    unit_price=amount(line["purchase_unit_price"]),
                    tax_code=self.ref(line.get("tax_code"), TaxCode),
                    division=self.ref(line.get("division"), Division),
                    project=self.ref(line.get("project"), Project),
                )
            post_claim(claim, self.actor, "expense_claim")
            self.link(row, claim)
            return
        self.link(row, doc)


def attach_party_dimensions(loader: Any, row: Any) -> None:
    source = loader.lines.get(str(row.source_object_id), [])
    posted = list(
        PostingLine.objects.filter(business=loader.business, posting__source__document_id=row.destination_id)
        .select_related("posting")
        .order_by("position")
    )
    used = set()
    for line in source:
        for kind, model in [("employee", Employee), ("expense_claim_payer", ExpenseClaimsPayer)]:
            key = line.get(kind + "_id")
            value = amount(line["base_amount"])
            if not key or not value:
                continue
            party = loader.ref(key, model)
            account = loader.source_account(line)
            if party is None or account.pk != party.control_account_id:
                continue
            division = loader.ref(line.get("division_id"), Division)
            project = loader.ref(line.get("project_id"), Project)
            target = next(
                (
                    candidate
                    for candidate in posted
                    if candidate.pk not in used
                    and candidate.account_id == account.pk
                    and candidate.posting.effective_date == day(line["date"])
                    and candidate.debit_base - candidate.credit_base == value
                    and candidate.division_id == (division.pk if division else None)
                    and candidate.project_id == (project.pk if project else None)
                ),
                None,
            )
            if target is None:
                raise MigrationError("Partida histórica de acreedor sin correspondencia contable.")
            if target.currency_id != party.currency_id:
                raise MigrationError(
                    "Movimiento de acreedor histórico requiere conversión de su moneda original."
                )
            used.add(target.pk)
            DimensionAllocation.objects.create(
                business=loader.business, posting_line=target, kind=kind, object_id=party.pk
            )
