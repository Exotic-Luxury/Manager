from decimal import Decimal

import pytest
from test_documents import cash, invoice, post_cash, request, reverse
from test_documents import trade as trade
from test_finance import finance as finance

from apps.businesses.models import BusinessMembership, MembershipModule, Role
from apps.ledger.models import Posting
from apps.reports.models import SavedReport

pytestmark = pytest.mark.django_db(transaction=True)


def report(f, kind, **params):
    response = f["client"].get(f"/api/v1/businesses/{f['business'].pk}/reports/{kind}/", params)
    assert response.status_code == 200, response.content
    return response.json()


def ledger_row(f, debit, credit, amount, day="2026-12-19", division=None):
    lines = [
        {"account_id": debit["id"], "currency_id": str(f["base"].pk), "debit": amount, "credit": "0"},
        {"account_id": credit["id"], "currency_id": str(f["base"].pk), "debit": "0", "credit": amount},
    ]
    if division:
        lines[0]["division_id"] = division
    entry = request(f, "journal_entries", {"entry_date": day, "description": "Aporte", "lines": lines})
    return request(f, f"journal_entries/{entry['id']}/post", {}, expected=200, version=entry["version"])


def numeric(data, field):
    return Decimal(data[field])


def test_financial_reports_historical_and_period_reconciliation(trade):
    f = trade
    ledger_row(f, f["cash"], f["capital"], "1000")
    purchase = invoice(f)
    sale = invoice(f, sale=True, price="200")
    post_cash(f, cash(f, invoice_doc=purchase, amount="60"))
    receipt = post_cash(f, cash(f, sale=True, invoice_doc=sale, amount="40"), sale=True)
    reverse(f, "receipts", receipt, "2027-01-10")
    post_cash(f, cash(f, sale=True, invoice_doc=sale, amount="238", document_date="2027-01-11"), sale=True)
    post_cash(
        f,
        cash(
            f,
            document_date="2027-01-12",
            lines=[{"account_id": f["cost"]["id"], "description": "Gasto enero", "amount": "10"}],
        ),
    )
    trial = report(f, "trial_balance", date_from="2027-01-01", date_to="2027-01-31")
    assert trial["balanced"] and numeric(trial, "total_debit") == numeric(trial, "total_credit") == 288
    assert numeric(trial, "opening_difference") == numeric(trial, "closing_difference") == 0
    balance = report(f, "balance_sheet", date_to="2027-01-31", comparison_date_to="2026-12-31")
    assert balance["balanced"]
    assert (
        numeric(balance["totals"], "assets") == numeric(balance["totals"], "liabilities_and_equity") == 1168
    )
    assert (
        numeric(balance["totals"], "equity") == 1090
        and numeric(balance["totals"], "accumulated_result") == 90
    )
    assert (
        numeric(balance["comparison_totals"], "assets") == 1178
        and numeric(balance["comparison_totals"], "equity") == 1100
    )
    profit = report(
        f,
        "profit_and_loss",
        date_from="2027-01-01",
        date_to="2027-01-31",
        comparison_date_from="2026-12-01",
        comparison_date_to="2026-12-31",
    )
    assert numeric(profit["totals"], "net_income") == -10
    assert (
        numeric(profit["comparison_totals"], "income") == 200
        and numeric(profit["comparison_totals"], "expenses") == 100
    )
    gl = report(
        f,
        "general_ledger",
        account_id=f["cash"]["id"],
        date_from="2027-01-01",
        date_to="2027-01-31",
        page_size=1,
        page=2,
    )
    assert gl["count"] == 3 and numeric(gl, "opening") == 980 and numeric(gl, "closing") == 1168
    assert numeric(gl["results"][0], "balance") == 1178
    bank = report(f, "bank_balances", date_from="2027-01-01", date_to="2027-01-31")
    assert numeric(bank, "opening_base") == 980 and numeric(bank, "inflow_base") == 238
    assert numeric(bank, "outflow_base") == 50 and numeric(bank, "closing_base") == 1168
    ar = report(f, "portfolio", side="receivable", date_to="2026-12-31")
    assert (
        ar["reconciled"]
        and numeric(ar, "outstanding_base") == 198
        and numeric(ar["aging"], "days_1_30") == 198
    )
    later = report(f, "portfolio", side="receivable", date_to="2027-01-31")
    assert later["reconciled"] and later["count"] == 0 and numeric(later, "net_base") == 0
    ap = report(f, "portfolio", side="payable", date_to="2027-01-31")
    assert ap["reconciled"] and numeric(ap, "outstanding_base") == numeric(ap["aging"], "days_31_60") == 59
    dashboard = report(f, "dashboard", date_from="2026-12-01", date_to="2027-01-31")
    assert (
        numeric(dashboard, "liquidity") == 1168
        and numeric(dashboard, "payable") == 59
        and numeric(dashboard, "receivable") == 0
    )
    assert numeric(dashboard, "net_income") == 90
    assert [numeric(row, "net_income") for row in dashboard["evolution"]] == [100, -10]
    # Posting of a manual entry to a control account is visible in the reconciliation difference from the subledger.
    ledger_row(f, f["receivable"], f["capital"], "5", "2027-01-15")
    ar = report(f, "portfolio", side="receivable", date_to="2027-01-31")
    assert ar["reconciled"] and numeric(ar, "ledger_control_base") == numeric(ar, "other_control_base") == 5
    assert numeric(ar, "difference_base") == 0


def test_historical_advance_aging_and_filters(trade):
    f = trade
    sale = invoice(f, sale=True, price="100", tax=False)
    receipt = post_cash(f, cash(f, sale=True, advance="30"), sale=True)
    applied = post_cash(
        f,
        cash(
            f,
            sale=True,
            invoice_doc=sale,
            amount="20",
            bank_account_id=None,
            advance_from_id=receipt["id"],
            document_date="2026-12-21",
        ),
        sale=True,
    )
    before = report(f, "portfolio", side="receivable", date_to="2026-12-20")
    assert (
        before["reconciled"]
        and numeric(before, "outstanding_base") == 100
        and numeric(before, "advances_base") == 30
    )
    after = report(f, "portfolio", side="receivable", date_to="2026-12-21")
    assert (
        after["reconciled"]
        and numeric(after, "outstanding_base") == 80
        and numeric(after, "advances_base") == 10
    )
    assert numeric(before, "net_base") == numeric(after, "net_base") == 70
    filtered = report(
        f,
        "portfolio",
        side="receivable",
        date_to="2026-12-22",
        party_id=f["customer"]["id"],
        overdue_only=True,
    )
    assert (
        filtered["reconciled"] is None
        and filtered["count"] == 1
        and numeric(filtered, "outstanding_base") == 80
    )
    reverse(f, "receipts", applied, "2027-01-10")
    assert numeric(report(f, "portfolio", side="receivable", date_to="2027-01-10"), "advances_base") == 30


def test_csv_escapes_control_and_formula_prefixes():
    from apps.reports.api import csv_cell

    for value in ("\tname", "\nname", "\rname", "  =name", "＠name", "＋name", "－name", "＝name"):
        assert csv_cell(value) == "'" + value
    assert csv_cell("-12.50") == "-12.50"
    assert csv_cell("A-01") == "A-01"


def test_division_and_report_permissions_exports_presets(finance):
    f = finance
    division = f["request"]("divisions", {"code": "D1", "name": "División"})
    ledger_row(f, f["cash"], f["capital"], "10", division=division["id"])
    partial = report(f, "trial_balance", date_to="2026-12-31", division_id=division["id"])
    assert not partial["balanced"] and numeric(partial, "closing_difference") == 10
    assert report(f, "trial_balance", date_to="2026-12-31")["balanced"]
    url = f"/api/v1/businesses/{f['business'].pk}/reports/"
    f["request"]("ledger/accounts", {"code": "=TEST", "name": "=FORMULA", "group_id": f["asset"]["id"]})
    exported = f["client"].get(url + "trial_balance/", {"date_to": "2026-12-31", "export": "csv"})
    assert exported.status_code == 200 and exported["Content-Type"].startswith("text/csv")
    assert "'=FORMULA" in exported.content.decode()
    saved = request(
        f,
        "reports/saved",
        {"name": "Balance diciembre", "report": "balance_sheet", "filters": {"date_to": "2026-12-31"}},
    )
    assert saved["filters"]["date_to"] == "2026-12-31" and saved["version"] == 1
    request(
        f,
        "reports/saved",
        {"name": "Inválido", "report": "balance_sheet", "filters": {"invalid": "x"}},
        expected=400,
    )
    assert SavedReport.objects.filter(business=f["business"]).count() == 1
    assert (
        f["client"]
        .get(url + "profit_and_loss/", {"date_from": "2027-02-01", "date_to": "2027-01-01"})
        .status_code
        == 400
    )
    membership = BusinessMembership.objects.get(business=f["business"], user=f["user"])
    membership.role = Role.VIEWER
    membership.all_modules = False
    membership.save()
    MembershipModule.objects.create(membership=membership, code="reports")
    assert report(f, "balance_sheet", date_to="2026-12-31")["balanced"]
    ledger = report(f, "general_ledger", account_id=f["cash"]["id"], date_to="2026-12-31")
    assert ledger["results"][0]["document_id"] is None and ledger["results"][0]["posting_id"] is None
    assert f["client"].get(url + "portfolio/").status_code == 404
    assert f["client"].get(url + "bank_balances/").status_code == 404
    request(
        f, "reports/saved", {"name": "Sin permiso", "report": "trial_balance", "filters": {}}, expected=403
    )
    MembershipModule.objects.filter(membership=membership, code="reports").delete()
    assert f["client"].get(url + "balance_sheet/").status_code == 404
    assert Posting.objects.filter(business=f["business"]).count() == 1
