from decimal import Decimal

import pytest
from test_documents import commercial, get, request, trade  # noqa: F401
from test_finance import finance  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)


def test_fee_time_and_tax_certificate(trade):  # noqa: F811
    f = trade
    group = next(row["id"] for row in get(f, "ledger/account_groups")["results"] if row["kind"] == "asset")
    tax_receivable = request(
        f,
        "ledger/accounts",
        {"code": "RET-P", "name": "Retención pendiente", "group_id": group, "role": "tax"},
    )
    tax_recognized = request(
        f,
        "ledger/accounts",
        {"code": "RET-R", "name": "Retención certificada", "group_id": group, "role": "tax"},
    )
    accrued = request(f, "ledger/accounts", {"code": "TFA", "name": "Tiempo por facturar", "group_id": group})

    def post(resource, data):
        draft = request(f, resource, data)
        return request(f, resource + "/" + draft["id"] + "/post", {}, version=draft["version"], expected=200)

    invoice = post(
        "sales_invoices",
        commercial(
            f,
            sale=True,
            price="200",
            tax=False,
            withholding_amount="20",
            withholding_account_id=tax_receivable["id"],
            due_date="2026-12-19",
        ),
    )
    assert Decimal(invoice["outstanding"]) == 180
    fee = post(
        "late_payment_fees",
        {
            "invoice_id": invoice["id"],
            "document_date": "2026-12-20",
            "income_account_id": f["revenue"]["id"],
            "amount": "10",
        },
    )
    invoice = get(f, "sales_invoices/" + invoice["id"])
    assert Decimal(invoice["late_fee_amount"]) == 10
    assert Decimal(invoice["outstanding"]) == 190
    payment = post(
        "receipts",
        {
            "party_id": f["customer"]["id"],
            "currency_id": str(f["base"].pk),
            "document_date": "2026-12-21",
            "bank_account_id": f["bank"]["id"],
            "allocations": [{"invoice_id": invoice["id"], "amount": "190", "invoice_amount": "190"}],
            "advance_amount": "0",
            "lines": [],
        },
    )
    assert Decimal(get(f, "sales_invoices/" + invoice["id"])["outstanding"]) == 0
    request(
        f,
        "late_payment_fees/" + fee["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Pago pendiente"},
        version=fee["version"],
        expected=400,
    )
    request(
        f,
        "receipts/" + payment["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Corrección"},
        version=payment["version"],
        expected=200,
    )
    request(
        f,
        "late_payment_fees/" + fee["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Corrección"},
        version=fee["version"],
        expected=200,
    )
    assert Decimal(get(f, "sales_invoices/" + invoice["id"])["outstanding"]) == 180
    certificate = post(
        "withholding_tax_receipts",
        {
            "customer_id": f["customer"]["id"],
            "currency_id": str(f["base"].pk),
            "document_date": "2026-12-21",
            "receivable_account_id": tax_receivable["id"],
            "recognized_account_id": tax_recognized["id"],
            "amount": "12",
        },
    )
    over = request(
        f,
        "withholding_tax_receipts",
        {
            "customer_id": f["customer"]["id"],
            "currency_id": str(f["base"].pk),
            "document_date": "2026-12-21",
            "receivable_account_id": tax_receivable["id"],
            "recognized_account_id": tax_recognized["id"],
            "amount": "9",
        },
    )
    request(f, "withholding_tax_receipts/" + over["id"] + "/post", {}, version=over["version"], expected=400)
    entry = post(
        "billable_time",
        {
            "customer_id": f["customer"]["id"],
            "currency_id": str(f["base"].pk),
            "document_date": "2026-12-19",
            "hours": 2,
            "minutes": 30,
            "hourly_rate": "40",
            "accrued_account_id": accrued["id"],
            "income_account_id": f["revenue"]["id"],
        },
    )
    assert Decimal(entry["amount"]) == 100
    settlement = post(
        "billable_time/settlements",
        {
            "entry_id": entry["id"],
            "invoice_id": invoice["id"],
            "mode": "invoice",
            "document_date": "2026-12-21",
        },
    )
    assert get(f, "billable_time/" + entry["id"])["billing_status"] == "invoice"
    request(
        f,
        "billable_time/" + entry["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Tiene factura"},
        version=entry["version"],
        expected=400,
    )
    for resource, document in [
        ("billable_time/settlements", settlement),
        ("billable_time", entry),
        ("withholding_tax_receipts", certificate),
    ]:
        request(
            f,
            resource + "/" + document["id"] + "/reverse",
            {"effective_date": "2026-12-21", "reason": "Corrección"},
            version=document["version"],
            expected=200,
        )
    invoice = get(f, "sales_invoices/" + invoice["id"])
    request(
        f,
        "sales_invoices/" + invoice["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Corrección"},
        version=invoice["version"],
        expected=200,
    )
    assert get(f, "ledger/trial_balance")["balanced"]


def test_native_manager_service_charges():
    from pathlib import Path
    from uuid import UUID

    from apps.billable_time.models import BillableTimeEntry
    from apps.common.document_services import invoice_balance
    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import load_snapshot
    from apps.sales_invoices.models import SalesInvoice
    from apps.users.models import User

    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_service_charges")
    actor = User.objects.create_superuser("charges_etl", password="test-only-charges-password")
    target = UUID("1d2e5ed9-946c-45fd-ad52-4db7ee39c402")
    try:
        run = load_snapshot(snapshot, target, actor)
    except Exception:
        from apps.legacy_import.models import ImportRun
        existing=ImportRun.objects.get(business_id=target)
        pytest.fail(str(existing.reconciliation))
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    invoice = SalesInvoice.objects.get(business=run.business, reference="FV-MORA")
    assert invoice_balance(invoice) == (Decimal(190), Decimal(190))
    assert (
        BillableTimeEntry.objects.get(business=run.business, description="Asesoría")
        .settlements.filter(status="posted")
        .exists()
    )
    assert load_snapshot(snapshot, target, actor).pk == run.pk
