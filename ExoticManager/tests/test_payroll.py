from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from test_documents import get, request, trade  # noqa: F401
from test_finance import finance  # noqa: F401

from apps.employees.models import Employee
from apps.payslips.models import PayslipLine
from apps.specialized.models import DimensionAllocation

pytestmark = pytest.mark.django_db(transaction=True)


def test_payroll_expenses_and_settlement(trade):  # noqa: F811
    f = trade
    group = next(
        row["id"] for row in get(f, "ledger/account_groups")["results"] if row["kind"] == "liability"
    )
    control = request(
        f, "ledger/accounts", {"code": "EMP", "name": "Compromisos con empleados", "group_id": group}
    )
    deductions = request(
        f, "ledger/accounts", {"code": "DED", "name": "Retenciones nómina", "group_id": group}
    )

    def create_party(resource, code):
        return request(
            f,
            resource,
            {
                "code": code,
                "name": code,
                "currency_id": str(f["base"].pk),
                "control_account_id": control["id"],
            },
        )

    employee = create_party("employees", "E001")
    payer = create_party("expense_claims/payers", "G001")
    earning = request(
        f, "payslips/items", {"name": "Salario", "kind": "earning", "expense_account_id": f["cost"]["id"]}
    )
    deduction = request(
        f,
        "payslips/items",
        {"name": "Deducción", "kind": "deduction", "liability_account_id": deductions["id"]},
    )
    contribution = request(
        f,
        "payslips/items",
        {
            "name": "Aporte",
            "kind": "contribution",
            "expense_account_id": f["cost"]["id"],
            "liability_account_id": deductions["id"],
        },
    )

    def post(resource, doc):
        return request(f, f"{resource}/{doc['id']}/post", {}, version=doc["version"], expected=200)

    slip = post(
        "payslips",
        request(
            f,
            "payslips",
            {
                "employee_id": employee["id"],
                "document_date": "2026-12-19",
                "period_start": "2026-12-01",
                "period_end": "2026-12-19",
                "reference": "NOM-1",
                "lines": [
                    {"item_id": earning["id"], "unit_price": "1000"},
                    {"item_id": deduction["id"], "unit_price": "100"},
                    {"item_id": contribution["id"], "unit_price": "200"},
                ],
            },
        ),
    )
    assert Decimal(slip["net_amount"]) == 900
    assert Decimal(slip["total_base"]) == 1200
    assert Decimal(get(f, "employees/" + employee["id"])["outstanding"]) == 900
    employee_claim = post(
        "expense_claims",
        request(
            f,
            "expense_claims",
            {
                "employee_id": employee["id"],
                "document_date": "2026-12-19",
                "lines": [{"account_id": f["cost"]["id"], "unit_price": "20"}],
            },
        ),
    )
    assert Decimal(employee_claim["net_amount"]) == 20
    claim = post(
        "expense_claims",
        request(
            f,
            "expense_claims",
            {
                "payer_id": payer["id"],
                "document_date": "2026-12-19",
                "lines": [
                    {"account_id": f["cost"]["id"], "unit_price": "100", "tax_code_id": f["tax_code"]["id"]}
                ],
            },
        ),
    )
    assert Decimal(claim["net_amount"]) > 100
    assert Decimal(get(f, "expense_claims/payers/" + payer["id"])["outstanding"]) == Decimal(
        claim["net_amount"]
    )
    payment = post(
        "employees/payments",
        request(
            f,
            "employees/payments",
            {
                "employee_id": employee["id"],
                "bank_account_id": f["bank"]["id"],
                "document_date": "2026-12-20",
                "amount": "920",
            },
        ),
    )
    assert Decimal(get(f, "employees/" + employee["id"])["outstanding"]) == 0
    reimbursement = post(
        "expense_claims/reimbursements",
        request(
            f,
            "expense_claims/reimbursements",
            {
                "payer_id": payer["id"],
                "bank_account_id": f["bank"]["id"],
                "document_date": "2026-12-20",
                "amount": claim["net_amount"],
            },
        ),
    )
    assert Decimal(get(f, "expense_claims/payers/" + payer["id"])["outstanding"]) == 0
    request(
        f,
        "payslips/" + slip["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Pendiente pago"},
        version=slip["version"],
        expected=400,
    )
    for resource, doc in [
        ("employees/payments", payment),
        ("expense_claims/reimbursements", reimbursement),
        ("expense_claims", claim),
        ("expense_claims", employee_claim),
        ("payslips", slip),
    ]:
        request(
            f,
            resource + "/" + doc["id"] + "/reverse",
            {"effective_date": "2026-12-21", "reason": "Reversión de ensayo"},
            version=doc["version"],
            expected=200,
        )
    assert Decimal(get(f, "employees/" + employee["id"])["outstanding"]) == 0
    assert Decimal(get(f, "expense_claims/payers/" + payer["id"])["outstanding"]) == 0
    assert get(f, "ledger/trial_balance")["balanced"]
    assert DimensionAllocation.objects.filter(business=f["business"], kind="employee").count() == 6
    with pytest.raises(IntegrityError), transaction.atomic():
        PayslipLine.objects.filter(document_id=slip["id"]).update(unit_price=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        Employee.objects.filter(pk=employee["id"]).update(control_account_id=deductions["id"])


def test_manager_payroll_and_expenses_reconciled():
    from pathlib import Path
    from uuid import UUID

    from apps.expense_claims.models import ExpenseClaimsPayer
    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import load_snapshot
    from apps.specialized.party_services import party_balance
    from apps.users.models import User

    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_payroll")
    actor = User.objects.create_superuser("payroll_etl", password="test-only-payroll-etl-password")
    target = UUID("1d2e5ed9-946c-45fd-ad52-4db7ee39c398")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    assert run.reconciliation["periods"][0]["official_payroll_verified"]
    employee = Employee.objects.get(business=run.business, code="E-01")
    payer = ExpenseClaimsPayer.objects.get(business=run.business, name="Acreedor piloto")
    assert party_balance(employee)["outstanding_base"] == 720
    assert party_balance(payer)["outstanding_base"] == 70
    assert load_snapshot(snapshot, target, actor).pk == run.pk
