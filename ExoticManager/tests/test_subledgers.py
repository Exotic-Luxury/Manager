from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from test_documents import get, request, trade  # noqa: F401
from test_finance import finance  # noqa: F401

from apps.capital_accounts.models import CapitalAllocation
from apps.investments.models import InvestmentMovement

pytestmark = pytest.mark.django_db(transaction=True)


def test_investments_capital_and_special_accounts(trade):  # noqa: F811
    f = trade
    groups = {row["kind"]: row["id"] for row in get(f, "ledger/account_groups")["results"]}

    def account(code, kind):
        return request(f, "ledger/accounts", {"code": code, "name": code, "group_id": groups[kind]})

    cost = account("INV", "asset")
    adjustment = account("VAL", "asset")
    realized = account("GAN", "income")
    unrealized = account("NOREAL", "income")
    investment = request(
        f,
        "investments",
        {
            "code": "ACC",
            "name": "Inversión",
            "cost_account_id": cost["id"],
            "valuation_account_id": adjustment["id"],
            "realized_account_id": realized["id"],
            "unrealized_account_id": unrealized["id"],
        },
    )

    def post(resource, data):
        draft = request(f, resource, data)
        return request(f, resource + "/" + draft["id"] + "/post", {}, version=draft["version"], expected=200)

    header = {"investment_id": investment["id"], "offset_account_id": f["cash"]["id"]}
    bought = post(
        "investments/transactions",
        {
            **header,
            "operation": "buy",
            "quantity": "10",
            "amount_base": "1000",
            "document_date": "2026-12-19",
        },
    )
    valuation = post(
        "investments/valuations",
        {"investment_id": investment["id"], "document_date": "2026-12-20", "market_price_base": "120"},
    )
    assert Decimal(valuation["variation_base"]) == 200
    sold = post(
        "investments/transactions",
        {**header, "operation": "sell", "quantity": "4", "amount_base": "500", "document_date": "2026-12-21"},
    )
    assert Decimal(sold["historical_cost_base"]) == 400
    assert Decimal(sold["released_valuation_base"]) == 80
    value = get(f, "investments/" + investment["id"])
    assert Decimal(value["quantity"]) == 6
    assert Decimal(value["cost_base"]) == 600
    assert Decimal(value["carrying_base"]) == 720
    request(
        f,
        "investments/valuations/" + valuation["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Antes de venta"},
        version=valuation["version"],
        expected=400,
    )
    for resource, doc in [
        ("investments/transactions", sold),
        ("investments/valuations", valuation),
        ("investments/transactions", bought),
    ]:
        request(
            f,
            resource + "/" + doc["id"] + "/reverse",
            {"effective_date": "2026-12-21", "reason": "Corrección"},
            version=doc["version"],
            expected=200,
        )
    assert Decimal(get(f, "investments/" + investment["id"])["quantity"]) == 0
    assert Decimal(get(f, "investments/" + investment["id"])["carrying_base"]) == 0
    capital = request(
        f,
        "capital_accounts",
        {
            "code": "SOC",
            "name": "Socio",
            "currency_id": str(f["base"].pk),
            "control_account_id": f["capital"]["id"],
        },
    )
    category = request(f, "capital_accounts/subaccounts", {"name": "Aportes"})
    contribution = post(
        "capital_accounts/transactions",
        {
            "account_id": capital["id"],
            "subaccount_id": category["id"],
            "offset_account_id": f["cash"]["id"],
            "document_date": "2026-12-21",
            "side": "credit",
            "amount": "300",
        },
    )
    assert Decimal(get(f, "capital_accounts/" + capital["id"])["balance_base"]) == -300
    breakdown = get(f, "capital_accounts/" + capital["id"] + "/breakdown")
    assert Decimal(breakdown[0]["balance_base"]) == -300
    special_account = account("ESP", "asset")
    special = request(
        f,
        "special_accounts",
        {"name": "Préstamo", "currency_id": str(f["base"].pk), "control_account_id": special_account["id"]},
    )
    loan = post(
        "special_accounts/transactions",
        {
            "account_id": special["id"],
            "offset_account_id": f["cash"]["id"],
            "document_date": "2026-12-21",
            "side": "debit",
            "amount": "100",
        },
    )
    assert Decimal(get(f, "special_accounts/" + special["id"])["balance_base"]) == 100
    for resource, doc in [
        ("capital_accounts/transactions", contribution),
        ("special_accounts/transactions", loan),
    ]:
        request(
            f,
            resource + "/" + doc["id"] + "/reverse",
            {"effective_date": "2026-12-21", "reason": "Corrección"},
            version=doc["version"],
            expected=200,
        )
    assert Decimal(get(f, "capital_accounts/" + capital["id"])["balance_base"]) == 0
    assert Decimal(get(f, "special_accounts/" + special["id"])["balance_base"]) == 0
    assert get(f, "ledger/trial_balance")["balanced"]
    assert InvestmentMovement.objects.filter(business=f["business"]).count() == 4
    assert CapitalAllocation.objects.filter(business=f["business"]).count() == 2
    with pytest.raises(IntegrityError), transaction.atomic():
        InvestmentMovement.objects.filter(business=f["business"]).update(quantity=1)


def test_native_manager_subledgers():
    from pathlib import Path
    from uuid import UUID

    from apps.capital_accounts.models import CapitalAccount
    from apps.investments.models import Investment
    from apps.investments.services import investment_balance
    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import load_snapshot
    from apps.special_accounts.models import SpecialAccount
    from apps.specialized.subledger_services import balance
    from apps.users.models import User

    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_subledgers")
    actor = User.objects.create_superuser("subledger_etl", password="test-only-subledger-password")
    target = UUID("1d2e5ed9-946c-45fd-ad52-4db7ee39c400")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    assert run.reconciliation["periods"][0]["specialized_subledgers_verified"]
    investment = Investment.objects.get(business=run.business, code="INV-1")
    capital = CapitalAccount.objects.get(business=run.business, code="SOC-1")
    special = SpecialAccount.objects.get(business=run.business, code="ESP-1")
    assert investment_balance(investment)["quantity"] == 10
    assert investment_balance(investment)["cost_base"] == 1000
    assert balance(capital)["balance_base"] == -300
    assert balance(special)["balance_base"] == 200
    assert load_snapshot(snapshot, target, actor).pk == run.pk


def test_native_manager_subledger_opening():
    from datetime import date
    from pathlib import Path
    from uuid import UUID

    from apps.capital_accounts.models import CapitalAccount
    from apps.employees.models import Employee
    from apps.investments.models import Investment
    from apps.investments.services import investment_balance
    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import activate, load_snapshot
    from apps.opening_balances.models import OpeningBalanceImport
    from apps.opening_balances.services import reverse_opening_balance
    from apps.special_accounts.models import SpecialAccount
    from apps.specialized.party_services import party_balance
    from apps.specialized.subledger_services import balance
    from apps.users.models import User

    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_subledger_opening")
    actor = User.objects.create_superuser("subledger_opening_etl", password="test-only-subledger-opening")
    target = UUID("e3f53966-e98c-4ae5-bb71-acd1f17c46f4")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    investment = Investment.objects.get(business=run.business, code="INV-INI")
    capital = CapitalAccount.objects.get(business=run.business, code="CAP-INI")
    special = SpecialAccount.objects.get(business=run.business, code="ESP-INI")
    employee = Employee.objects.get(business=run.business, code="EMP-INI")
    assert investment_balance(investment)["quantity"] == 10
    assert investment_balance(investment)["cost_base"] == 500
    assert balance(capital)["balance_base"] == -200
    assert balance(special)["balance_base"] == 100
    assert party_balance(employee)["outstanding"] == 400
    assert party_balance(employee)["outstanding_base"] == 400
    assert CapitalAllocation.objects.filter(business=run.business, subaccount__name="Sin categoría").count() == 1
    assert load_snapshot(snapshot, target, actor).pk == run.pk

    opening = OpeningBalanceImport.objects.get(business=run.business)
    activate(run, actor, "APROBACION-SINTETICA-APERTURA")
    reverse_opening_balance(
        business=run.business, actor=actor, entry_id=opening.pk, version=opening.version,
        effective_date=date(2026, 12, 19), reason="Reversión de prueba",
    )
    assert investment_balance(investment)["quantity"] == 0
    assert investment_balance(investment)["cost_base"] == 0
    assert balance(capital)["balance_base"] == 0
    assert balance(special)["balance_base"] == 0
    assert party_balance(employee)["outstanding_base"] == 0


def test_native_investment_market_prices_reconciled_over_time():
    from datetime import date
    from pathlib import Path
    from uuid import UUID

    from apps.investments.models import Investment, InvestmentValuation
    from apps.investments.services import investment_balance
    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import load_snapshot
    from apps.users.models import User

    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_investment_prices")
    actor = User.objects.create_superuser("investment_price_etl", password="test-only-investment-price")
    target = UUID("10b42047-c48e-4a9b-8e68-6ef224819fa2")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    assert all(row["matches"] and row["specialized_subledgers_verified"] for row in run.reconciliation["periods"])
    investment = Investment.objects.get(business=run.business, code="INV-PRICE")
    sold = Investment.objects.get(business=run.business, code="INV-SOLD")
    for cutoff, cost, quantity, market in [
        (date(2025, 12, 31), 1000, 10, 1200),
        (date(2026, 1, 2), 600, 6, 720),
        (date(2026, 1, 3), 600, 6, 540),
        (date(2026, 1, 4), 800, 8, 720),
    ]:
        assert investment_balance(investment, cutoff) == {
            "cost_base": cost, "quantity": quantity, "valuation_base": market - cost, "carrying_base": market,
        }
    assert investment_balance(sold, date(2025, 12, 31))["carrying_base"] == 120
    assert investment_balance(sold)["carrying_base"] == 0
    assert investment_balance(sold)["valuation_base"] == 0
    assert InvestmentValuation.objects.filter(business=run.business, status="posted").count() == 6
    assert run.object_maps.filter(source_type="investment_market_price", status="loaded").count() == 4
    assert load_snapshot(snapshot, target, actor).pk == run.pk


def test_native_foreign_currency_opening_preserves_currency_and_base():
    from datetime import date
    from pathlib import Path
    from uuid import UUID

    from apps.currencies.models import ExchangeRate
    from apps.employees.models import Employee
    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import load_snapshot
    from apps.special_accounts.models import SpecialAccount
    from apps.specialized.party_services import party_balance
    from apps.specialized.subledger_services import balance
    from apps.users.models import User

    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_foreign_opening")
    actor = User.objects.create_superuser("foreign_opening_etl", password="test-only-foreign-opening")
    target = UUID("e3f53966-e98c-4ae5-bb71-acd1f17c46f5")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    employee = Employee.objects.get(business=run.business, code="EMP-INI")
    special = SpecialAccount.objects.get(business=run.business, code="ESP-INI")
    assert employee.currency.currency_id == "USD"
    assert special.currency.currency_id == "EUR"
    assert party_balance(employee) == {"outstanding": 400, "outstanding_base": 800}
    assert balance(special) == {"balance": 100, "balance_base": 400}
    assert ExchangeRate.objects.get(currency=employee.currency, effective_date=date.min).rate_to_base == 2
    assert ExchangeRate.objects.get(currency=special.currency, effective_date=date.min).rate_to_base == 4
    assert load_snapshot(snapshot, target, actor).pk == run.pk
