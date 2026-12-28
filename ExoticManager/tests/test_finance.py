from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Barrier, Event

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, close_old_connections, transaction
from django.utils import timezone
from psycopg import Error as PostgreSQLError
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.audit.models import AuditEntry
from apps.businesses.models import BusinessMembership, Role
from apps.businesses.services import create_business
from apps.common.concurrency import VersionConflict
from apps.common.json_contract import validate_keys
from apps.currencies.models import BusinessCurrency, ExchangeRate
from apps.customers.models import Customer
from apps.integrations.models import DomainEvent
from apps.journal_entries.models import JournalEntry, JournalEntryLine
from apps.journal_entries.services import post_journal
from apps.ledger.models import AccountingPeriod, AccountingSource, DocumentSequence, Posting, PostingLine
from apps.ledger.services import close_period
from apps.opening_balances.models import OpeningBalanceImport
from apps.taxes.models import TaxRate

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def finance():
    user = get_user_model().objects.create_user(username="financier", password="test-finance-password")
    business = create_business(actor=user, name="Contabilidad")
    other_user = get_user_model().objects.create_user(username="external", password="test-finance-password")
    other = create_business(actor=other_user, name="Ajena")
    client = APIClient()
    client.force_login(user)

    def request(resource, data=None, **kwargs):
        url = f"/api/v1/businesses/{business.pk}/{resource}/"
        response = client.post(url, data, format="json", **kwargs) if data is not None else client.get(url)
        assert response.status_code in (200, 201), (resource, response.status_code, response.content)
        validate_keys(response.json())
        return response.json()

    asset = request("ledger/account_groups", {"code": "1", "name": "Activo", "kind": "asset"})
    equity = request("ledger/account_groups", {"code": "3", "name": "Patrimonio", "kind": "equity"})
    liability = request("ledger/account_groups", {"code": "2", "name": "Pasivo", "kind": "liability"})
    income = request("ledger/account_groups", {"code": "4", "name": "Ingresos", "kind": "income"})
    expense = request("ledger/account_groups", {"code": "5", "name": "Gastos", "kind": "expense"})
    cash = request(
        "ledger/accounts", {"code": "1105", "name": "Caja", "group_id": asset["id"], "role": "bank_cash"}
    )
    capital = request("ledger/accounts", {"code": "3105", "name": "Capital", "group_id": equity["id"]})
    tax = request(
        "ledger/accounts", {"code": "2408", "name": "IVA", "group_id": liability["id"], "role": "tax"}
    )
    receivable = request(
        "ledger/accounts", {"code": "1305", "name": "Clientes", "group_id": asset["id"], "role": "receivable"}
    )
    payable = request(
        "ledger/accounts",
        {"code": "2205", "name": "Proveedores", "group_id": liability["id"], "role": "payable"},
    )
    revenue = request("ledger/accounts", {"code": "4105", "name": "Ventas", "group_id": income["id"]})
    cost = request("ledger/accounts", {"code": "5105", "name": "Gastos", "group_id": expense["id"]})
    period = request(
        "ledger/periods", {"name": "Diciembre", "start_date": "2026-12-01", "end_date": "2026-12-31"}
    )
    later = request("ledger/periods", {"name": "Enero", "start_date": "2027-01-01", "end_date": "2027-01-31"})
    base = BusinessCurrency.objects.get(business=business, currency_id="COP")
    return {
        "user": user,
        "business": business,
        "other": other,
        "client": client,
        "request": request,
        "cash": cash,
        "capital": capital,
        "tax": tax,
        "asset": asset,
        "period": period,
        "later": later,
        "base": base,
        "receivable": receivable,
        "payable": payable,
        "revenue": revenue,
        "cost": cost,
    }


def url(f, resource):
    return f"/api/v1/businesses/{f['business'].pk}/{resource}/"


def lines(f, debit="100.25", credit="100.25"):
    return [
        {"account_id": f["cash"]["id"], "currency_id": str(f["base"].pk), "debit": debit, "credit": "0"},
        {"account_id": f["capital"]["id"], "currency_id": str(f["base"].pk), "debit": "0", "credit": credit},
    ]


def draft(f, debit="100.25", credit="100.25"):
    return f["request"](
        "journal_entries",
        {"entry_date": "2026-12-19", "description": "Aporte", "lines": lines(f, debit, credit)},
    )


def post(f, entry, version=None):
    return f["client"].post(
        url(f, f"journal_entries/{entry['id']}/post"),
        {},
        format="json",
        HTTP_IF_MATCH=f'"{version or entry["version"]}"',
    )


def close(f, period):
    return f["client"].post(
        url(f, f"ledger/periods/{period['id']}/close"),
        {},
        format="json",
        HTTP_IF_MATCH=f'"{period["version"]}"',
    )


def test_balanced_post_and_reversal_are_atomic(finance):
    f = finance
    entry = draft(f)
    assert not Posting.objects.filter(business=f["business"]).exists()
    result = post(f, entry)
    assert result.status_code == 200, result.content
    posted = result.json()
    assert posted["status"] == "posted" and posted["reference"] == "AS-000001"
    posting = Posting.objects.get(pk=posted["posting_id"])
    assert posting.is_finalized
    assert posting.lines.count() == 2
    assert (
        sum(x.debit_base for x in posting.lines.all())
        == sum(x.credit_base for x in posting.lines.all())
        == Decimal("100.25")
    )
    report = f["request"]("ledger/trial_balance")
    assert report["balanced"] and Decimal(report["total_debit"]) == Decimal("100.25")
    assert post(f, entry).status_code == 412
    assert (
        f["client"]
        .patch(
            url(f, f"journal_entries/{entry['id']}"),
            {"description": "Alteración"},
            format="json",
            HTTP_IF_MATCH=f'"{posted["version"]}"',
        )
        .status_code
        == 400
    )
    assert close(f, f["period"]).status_code == 200
    closed_reversal = f["client"].post(
        url(f, f"journal_entries/{entry['id']}/reverse"),
        {"effective_date": "2026-12-30", "reason": "Corrección"},
        format="json",
        HTTP_IF_MATCH=f'"{posted["version"]}"',
    )
    assert closed_reversal.status_code == 400
    reverse = f["client"].post(
        url(f, f"journal_entries/{entry['id']}/reverse"),
        {"effective_date": "2027-01-10", "reason": "Corrección"},
        format="json",
        HTTP_IF_MATCH=f'"{posted["version"]}"',
    )
    assert reverse.status_code == 200, reverse.content
    reversal = Posting.objects.get(pk=reverse.json()["reversal_id"])
    assert reversal.reversal_of_id == posting.pk and reversal.reference == "RV-000001"
    balances = f["request"]("ledger/trial_balance")
    assert all(Decimal(row["balance"]) == 0 for row in balances["accounts"])
    assert DomainEvent.objects.filter(aggregate_id=entry["id"]).count() == 3
    assert AuditEntry.objects.filter(object_id=entry["id"]).count() == 3


def test_rollback_unbalanced_draft_and_closed_period(finance):
    f = finance
    entry = draft(f, "99.00", "100.00")
    response = post(f, entry)
    assert response.status_code == 400, response.content
    assert JournalEntry.objects.get(pk=entry["id"]).status == "draft"
    assert not Posting.objects.filter(business=f["business"]).exists()
    assert not AccountingSource.objects.filter(business=f["business"]).exists()
    assert DocumentSequence.objects.get(business=f["business"], kind="journal_entry").next_value == 1
    assert DomainEvent.objects.filter(aggregate_id=entry["id"]).count() == 1
    fixed = f["client"].patch(
        url(f, f"journal_entries/{entry['id']}"), {"lines": lines(f)}, format="json", HTTP_IF_MATCH='"1"'
    )
    assert fixed.status_code == 200, fixed.content
    assert close(f, f["period"]).status_code == 200
    assert post(f, fixed.json()).status_code == 400
    assert JournalEntry.objects.get(pk=entry["id"]).status == "draft"
    assert DocumentSequence.objects.get(business=f["business"], kind="journal_entry").next_value == 1


def test_database_rejects_unbalanced_commit_even_outside_services(finance):
    f = finance
    business = f["business"]
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        j = JournalEntry.objects.create(
            business=business, entry_date=date(2026, 12, 19), created_by=f["user"]
        )
        source = AccountingSource.objects.create(business=business, kind="journal_entry", document_id=j.pk)
        posting = Posting.objects.create(
            business=business,
            source=source,
            period_id=f["period"]["id"],
            base_currency=f["base"],
            base_decimal_places=2,
            reference="RAW-1",
            effective_date=j.entry_date,
            created_by=f["user"],
        )
        for position, (account, debit, credit) in enumerate(
            ((f["cash"], Decimal(5), Decimal(0)), (f["capital"], Decimal(0), Decimal(4))), 1
        ):
            line = JournalEntryLine.objects.create(
                business=business,
                journal_entry=j,
                account_id=account["id"],
                currency=f["base"],
                position=position,
                debit=debit,
                credit=credit,
            )
            PostingLine.objects.create(
                business=business,
                posting=posting,
                account_id=account["id"],
                currency=f["base"],
                currency_decimal_places=2,
                exchange_rate=Decimal(1),
                debit=debit,
                credit=credit,
                debit_base=debit,
                credit_base=credit,
                position=position,
                source_line_id=line.pk,
                account_code=account["code"],
                account_name=account["name"],
            )
        posting.is_finalized = True
        posting.save(update_fields=["is_finalized"])
        j.source = source
        j.reference = posting.reference
        j.status = "posted"
        j.posted_at = timezone.now()
        j.save()
        # All statements succeeded; PostgreSQL must reject at the outer commit.
        assert Posting.objects.filter(pk=posting.pk, is_finalized=True).exists()
    cause = caught.value.__cause__
    assert isinstance(cause, PostgreSQLError)
    assert cause.diag.constraint_name == "posting_balanced_at_commit"
    assert not Posting.objects.filter(business=business).exists()
    assert not AccountingSource.objects.filter(business=business).exists()
    assert not JournalEntry.objects.filter(business=business).exists()


def test_database_posted_immutability_and_cross_tenant_fk(finance):
    f = finance
    result = post(f, draft(f)).json()
    posting = Posting.objects.get(pk=result["posting_id"])
    for mutation in (
        lambda: Posting.objects.filter(pk=posting.pk).update(description="alterada"),
        lambda: Posting.objects.filter(pk=posting.pk).update(is_finalized=False),
        lambda: PostingLine.objects.filter(posting=posting).update(debit_base=Decimal(1)),
        lambda: PostingLine.objects.filter(posting=posting).delete(),
        lambda: JournalEntry.objects.filter(pk=result["id"]).update(description="alterado"),
        lambda: JournalEntryLine.objects.filter(journal_entry_id=result["id"]).delete(),
        lambda: Customer.objects.create(
            business=f["other"], name="Intruso", control_account_id=f["receivable"]["id"]
        ),
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            mutation()
    assert posting.lines.count() == 2
    assert not Customer.objects.filter(business=f["other"], name="Intruso").exists()
    assert close(f, f["period"]).status_code == 200
    with pytest.raises(IntegrityError), transaction.atomic():
        AccountingPeriod.objects.filter(pk=f["period"]["id"]).update(
            status="open", closed_at=None, closed_by=None
        )


def test_currency_rates_reversal_uses_historical_rate(finance):
    f = finance
    usd = f["request"]("currencies", {"currency_code": "USD"})
    rate = f["request"](
        "currencies/rates",
        {"currency_id": usd["id"], "effective_date": "2026-12-01", "rate_to_base": "4000.00"},
    )
    e = f["request"](
        "journal_entries",
        {
            "entry_date": "2026-12-19",
            "lines": [
                {"account_id": f["cash"]["id"], "currency_id": usd["id"], "debit": "10.00"},
                {"account_id": f["capital"]["id"], "currency_id": str(f["base"].pk), "credit": "40000.00"},
            ],
        },
    )
    result = post(f, e)
    assert result.status_code == 200, result.content
    p = Posting.objects.get(pk=result.json()["posting_id"])
    line = p.lines.get(position=1)
    assert line.exchange_rate == Decimal(4000) and line.debit_base == Decimal(40000)
    assert (
        f["client"]
        .patch(
            url(f, f"currencies/rates/{rate['id']}"),
            {"rate_to_base": "4200"},
            format="json",
            HTTP_IF_MATCH='"1"',
        )
        .status_code
        == 409
    )
    f["request"](
        "currencies/rates", {"currency_id": usd["id"], "effective_date": "2027-01-01", "rate_to_base": "4200"}
    )
    result2 = f["client"].post(
        url(f, f"journal_entries/{e['id']}/reverse"),
        {"effective_date": "2027-01-10", "reason": "Reverso"},
        format="json",
        HTTP_IF_MATCH='"2"',
    )
    assert result2.status_code == 200, result2.content
    line2 = PostingLine.objects.get(posting_id=result2.json()["reversal_id"], position=1)
    assert line2.credit_base == Decimal(40000) and line2.exchange_rate == Decimal(4000)
    assert line2.rate_source_id == line.rate_source_id
    with pytest.raises(IntegrityError), transaction.atomic():
        ExchangeRate.objects.filter(pk=rate["id"]).update(rate_to_base=Decimal(999))


def test_catalogues_taxes_and_custom_values(finance):
    f = finance
    supplier = f["request"](
        "suppliers",
        {
            "name": "Proveedor",
            "code": "P-01",
            "control_account_id": f["payable"]["id"],
            "payment_terms_days": 30,
        },
    )
    customer = f["request"](
        "customers", {"name": "Cliente", "code": "C-01", "control_account_id": f["receivable"]["id"]}
    )
    bank = f["request"](
        "bank_and_cash_accounts",
        {
            "name": "Caja principal",
            "code": "CA",
            "account_id": f["cash"]["id"],
            "currency_id": str(f["base"].pk),
            "account_type": "cash",
        },
    )
    assert bank["currency_code"] == "COP"
    product = f["request"](
        "non_inventory_items",
        {
            "name": "Servicio",
            "code": "P-02",
            "sales_price": "125.25",
            "sales_account_id": f["revenue"]["id"],
            "purchase_account_id": f["cost"]["id"],
        },
    )
    assert Decimal(product["sales_price"]) == Decimal("125.25")
    changed = f["client"].patch(
        url(f, f"suppliers/{supplier['id']}"), {"phone": "123"}, format="json", HTTP_IF_MATCH='"1"'
    )
    assert changed.status_code == 200, changed.content
    assert f["client"].get(url(f, "suppliers"), {"code": "P-01"}).json()["count"] == 1
    tax = f["request"]("taxes/codes", {"name": "IVA combinado", "code": "IVA"})
    rate = f["request"](
        "taxes/rates",
        {
            "tax_code_id": tax["id"],
            "effective_date": "2026-12-01",
            "mode": "standard",
            "components": [
                {"name": "IVA", "percentage": "19", "account_id": f["tax"]["id"]},
                {"name": "Retención", "percentage": "-2", "account_id": f["tax"]["id"]},
            ],
        },
    )
    quote = f["request"](
        "taxes/calculate",
        {
            "tax_code_id": tax["id"],
            "currency_id": str(f["base"].pk),
            "effective_date": "2026-12-19",
            "amount": "119.00",
            "amount_includes_tax": True,
        },
    )
    assert (
        Decimal(quote["base_amount"]) == 100
        and Decimal(quote["tax_amount"]) == 17
        and Decimal(quote["total_amount"]) == 117
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        TaxRate.objects.filter(pk=rate["id"]).update(reverse_charge=True)
    field = f["request"](
        "custom_fields/definitions",
        {
            "name": "Segmento",
            "code": "segmento",
            "resource": "customers",
            "field_type": "select",
            "options": ["A", "B"],
        },
    )
    response = f["client"].patch(
        url(f, f"custom_fields/values/customers/{customer['id']}"),
        {"values": [{"field_id": field["id"], "value": "A"}]},
        format="json",
        HTTP_IF_MATCH='"1"',
    )
    assert response.status_code == 200, response.content
    assert response.json()["values"][0]["value"] == "A" and response.json()["version"] == 2
    invalid = f["client"].patch(
        url(f, f"custom_fields/values/customers/{customer['id']}"),
        {"values": [{"field_id": field["id"], "value": "C"}]},
        format="json",
        HTTP_IF_MATCH='"2"',
    )
    assert invalid.status_code == 400
    assert (
        f["client"]
        .get(url(f, f"custom_fields/values/customers/{customer['id']}"))
        .json()["values"][0]["value"]
        == "A"
    )


def test_opening_balances_once_and_reverse(finance):
    f = finance
    opening = f["request"](
        "opening_balances", {"effective_date": "2026-12-01", "description": "Apertura", "lines": lines(f)}
    )
    assert opening["reference"] == "SI-000001"
    duplicate = f["client"].post(
        url(f, "opening_balances"), {"effective_date": "2026-12-01", "lines": lines(f)}, format="json"
    )
    assert (
        duplicate.status_code == 400
        and OpeningBalanceImport.objects.filter(business=f["business"]).count() == 1
    )
    reversal = f["client"].post(
        url(f, f"opening_balances/{opening['id']}/reverse"),
        {"effective_date": "2026-12-02", "reason": "Corrección"},
        format="json",
        HTTP_IF_MATCH='"1"',
    )
    assert reversal.status_code == 200, reversal.content
    assert reversal.json()["reversal_id"]
    assert all(Decimal(row["balance"]) == 0 for row in f["request"]("ledger/trial_balance")["accounts"])


def test_concurrent_postings_and_sequence(finance):
    f = finance
    entries = [draft(f) for _ in range(4)]
    barrier = Barrier(len(entries) + 1)

    def worker(entry):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            journal = post_journal(business=f["business"], actor=f["user"], entry_id=entry["id"], version=1)
            return journal.reference
        except VersionConflict:
            return "conflict"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(worker, entry) for entry in entries + [entries[0]]]
        results = [future.result(timeout=20) for future in futures]
    assert sorted(results) == ["AS-000001", "AS-000002", "AS-000003", "AS-000004", "conflict"]
    assert Posting.objects.filter(business=f["business"], is_finalized=True).count() == 4
    assert DocumentSequence.objects.get(business=f["business"], kind="journal_entry").next_value == 5


def test_close_and_post_are_serialized(finance):
    f = finance
    e = draft(f)
    locked = Event()
    started = Event()
    finish = Event()

    def closing():
        close_old_connections()
        try:
            with transaction.atomic():
                close_period(business=f["business"], actor=f["user"], period_id=f["period"]["id"], version=1)
                locked.set()
                assert finish.wait(timeout=10)
        finally:
            close_old_connections()

    def posting():
        close_old_connections()
        try:
            assert locked.wait(timeout=10)
            started.set()
            with pytest.raises(ValidationError):
                post_journal(business=f["business"], actor=f["user"], entry_id=e["id"], version=1)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        close_task = pool.submit(closing)
        post_task = pool.submit(posting)
        assert started.wait(timeout=10)
        finish.set()
        close_task.result(timeout=15)
        post_task.result(timeout=15)
    assert not Posting.objects.filter(business=f["business"]).exists()
    assert JournalEntry.objects.get(pk=e["id"]).status == "draft"


def test_role_and_tenant_permissions(finance):
    f = finance
    user = f["user"]
    outsider = f["other"]
    assert f["client"].get(f"/api/v1/businesses/{outsider.pk}/ledger/accounts/").status_code == 404
    membership = BusinessMembership.objects.get(user=user, business=f["business"])
    membership.role = Role.VIEWER
    membership.save(update_fields=["role"])
    assert f["client"].get(url(f, "ledger/accounts")).status_code == 200
    assert (
        f["client"].post(url(f, "ledger/accounts"), {"name": "X", "code": "X"}, format="json").status_code
        == 403
    )
    assert f["client"].get(url(f, "journal_entries")).status_code == 200
    assert (
        f["client"]
        .post(url(f, "journal_entries"), {"entry_date": "2026-12-19", "lines": lines(f)}, format="json")
        .status_code
        == 403
    )


def test_failure_after_posting_rolls_back_everything(finance, monkeypatch):
    from apps.journal_entries import services

    f = finance
    entry = draft(f)
    original = services.audit_journal

    def fail_after_audit(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("fallo simulado al confirmar")

    monkeypatch.setattr(services, "audit_journal", fail_after_audit)
    with pytest.raises(RuntimeError):
        services.post_journal(business=f["business"], actor=f["user"], entry_id=entry["id"], version=1)
    row = JournalEntry.objects.get(pk=entry["id"])
    assert row.status == "draft" and row.version == 1 and row.source_id is None
    assert not AccountingSource.objects.filter(business=f["business"]).exists()
    assert not Posting.objects.filter(business=f["business"]).exists()
    assert not PostingLine.objects.filter(business=f["business"]).exists()
    assert DomainEvent.objects.filter(aggregate_id=row.pk).count() == 1
    assert AuditEntry.objects.filter(object_id=row.pk).count() == 1
    assert DocumentSequence.objects.get(business=f["business"], kind="journal_entry").next_value == 1


def test_database_excludes_overlapping_periods(finance):
    f = finance
    with pytest.raises(IntegrityError), transaction.atomic():
        AccountingPeriod.objects.create(
            business=f["business"],
            name="Duplicado",
            start_date=date(2026, 12, 15),
            end_date=date(2027, 1, 10),
        )
    assert AccountingPeriod.objects.filter(business=f["business"]).count() == 2


def test_bank_currency_and_balance(finance):
    f = finance
    bank = f["request"](
        "bank_and_cash_accounts",
        {
            "name": "Banco COP",
            "code": "BC",
            "account_id": f["cash"]["id"],
            "currency_id": str(f["base"].pk),
        },
    )
    assert Decimal(bank["balance_base"]) == 0
    assert post(f, draft(f)).status_code == 200
    rows = f["request"]("bank_and_cash_accounts")
    assert Decimal(rows["results"][0]["balance_currency"]) == Decimal("100.25")
    assert Decimal(rows["results"][0]["balance_base"]) == Decimal("100.25")
    usd = f["request"]("currencies", {"currency_code": "USD"})
    f["request"](
        "currencies/rates", {"currency_id": usd["id"], "effective_date": "2026-12-01", "rate_to_base": "4000"}
    )
    e = f["request"](
        "journal_entries",
        {
            "entry_date": "2026-12-19",
            "lines": [
                {"account_id": f["cash"]["id"], "currency_id": usd["id"], "debit": "1"},
                {"account_id": f["capital"]["id"], "currency_id": str(f["base"].pk), "credit": "4000"},
            ],
        },
    )
    assert post(f, e).status_code == 400
    assert Posting.objects.filter(business=f["business"]).count() == 1
    assert (
        f["client"].delete(url(f, f"bank_and_cash_accounts/{bank['id']}"), HTTP_IF_MATCH='"1"').status_code
        == 409
    )


@pytest.mark.parametrize(
    ("mode", "components", "reverse", "expected"),
    [
        ("zero", [], False, ("119.00", "0.00", "119.00")),
        ("total", ["100"], False, ("0.00", "119.00", "119.00")),
        ("standard", ["19"], True, ("119.00", "22.61", "119.00")),
    ],
)
def test_tax_modes(finance, mode, components, reverse, expected):
    f = finance
    tax = f["request"]("taxes/codes", {"name": mode, "code": mode})
    f["request"](
        "taxes/rates",
        {
            "tax_code_id": tax["id"],
            "effective_date": "2026-12-01",
            "mode": mode,
            "reverse_charge": reverse,
            "components": [
                {"name": "Tax", "percentage": rate, "account_id": f["tax"]["id"]} for rate in components
            ],
        },
    )
    result = f["request"](
        "taxes/calculate",
        {
            "tax_code_id": tax["id"],
            "currency_id": str(f["base"].pk),
            "effective_date": "2026-12-19",
            "amount": "119",
            "amount_includes_tax": True,
        },
    )
    assert tuple(result[k] for k in ("base_amount", "tax_amount", "total_amount")) == expected
