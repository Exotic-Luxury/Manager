from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from django.db import IntegrityError, close_old_connections, transaction
from rest_framework.test import APIClient
from test_finance import finance as finance

from apps.audit.models import AuditEntry
from apps.common.json_contract import validate_keys
from apps.currencies.models import BusinessCurrency
from apps.integrations.models import DomainEvent, WebhookDelivery, WebhookSubscription
from apps.ledger.models import AccountingSource, DocumentSequence, Posting
from apps.payments.models import PaymentAllocation
from apps.purchase_orders.models import PurchaseOrder
from apps.sales_invoices.models import SalesInvoice

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def trade(finance):
    f = finance
    f["supplier"] = f["request"](
        "suppliers", {"name": "Proveedor", "code": "S-1", "control_account_id": f["payable"]["id"]}
    )
    f["customer"] = f["request"](
        "customers", {"name": "Cliente", "code": "C-1", "control_account_id": f["receivable"]["id"]}
    )
    f["bank"] = f["request"](
        "bank_and_cash_accounts",
        {
            "code": "B-1",
            "name": "Banco",
            "account_id": f["cash"]["id"],
            "currency_id": str(f["base"].pk),
        },
    )
    tax_code = f["request"]("taxes/codes", {"code": "IVA19", "name": "IVA 19%"})
    f["request"](
        "taxes/rates",
        {
            "tax_code_id": tax_code["id"],
            "effective_date": "2026-12-01",
            "mode": "standard",
            "reverse_charge": False,
            "components": [{"name": "IVA", "percentage": "19", "account_id": f["tax"]["id"]}],
        },
    )
    f["tax_code"] = tax_code
    f["item"] = f["request"](
        "non_inventory_items",
        {
            "code": "SERV-01",
            "name": "Servicio",
            "sales_account_id": f["revenue"]["id"],
            "purchase_account_id": f["cost"]["id"],
            "tax_code_id": tax_code["id"],
            "sales_price": "100",
            "purchase_price": "100",
        },
    )
    return f


def url(f, resource):
    return f"/api/v1/businesses/{f['business'].pk}/{resource}/"


def request(f, resource, data=None, *, method="post", expected=201, version=None, client=None, **headers):
    client = client or f["client"]
    if version is not None:
        headers["HTTP_IF_MATCH"] = f'"{version}"'
    r = getattr(client, method)(url(f, resource), data or {}, format="json", **headers)
    assert r.status_code == expected, (resource, r.status_code, r.content)
    if expected != 204:
        validate_keys(r.json())
        return r.json()
    return None


def get(f, resource):
    return request(f, resource, method="get", expected=200)


def commercial(f, *, sale=False, reference="", quantity="1", price="100", tax=True, **extra):
    line = (
        {"non_inventory_item_id": f["item"]["id"], "quantity": quantity, "unit_price": price}
        if tax
        else {
            "account_id": f["revenue" if sale else "cost"]["id"],
            "description": "Servicio sin impuesto",
            "quantity": quantity,
            "unit_price": price,
        }
    )
    return {
        "party_id": f["customer" if sale else "supplier"]["id"],
        "currency_id": str(f["base"].pk),
        "document_date": "2026-12-19",
        "reference": reference,
        "description": "Operación prueba",
        "lines": [line],
        **extra,
    }


def invoice(f, *, sale=False, **kwargs):
    resource = "sales_invoices" if sale else "purchase_invoices"
    doc = request(f, resource, commercial(f, sale=sale, **kwargs))
    return request(f, f"{resource}/{doc['id']}/post", {}, expected=200, version=doc["version"])


def cash(f, *, sale=False, invoice_doc=None, amount="50", advance="0", **kwargs):
    resource = "receipts" if sale else "payments"
    data = {
        "party_id": f["customer" if sale else "supplier"]["id"],
        "currency_id": str(f["base"].pk),
        "document_date": "2026-12-20",
        "bank_account_id": f["bank"]["id"],
        "advance_amount": advance,
        "description": "Tesorería prueba",
        "lines": [],
        "allocations": [{"invoice_id": invoice_doc["id"], "amount": amount, "invoice_amount": amount}]
        if invoice_doc
        else [],
        **kwargs,
    }
    return request(f, resource, data)


def post_cash(f, doc, *, sale=False):
    resource = "receipts" if sale else "payments"
    return request(f, f"{resource}/{doc['id']}/post", {}, expected=200, version=doc["version"])


def reverse(f, resource, doc, day="2026-12-25"):
    current = get(f, f"{resource}/{doc['id']}")
    return request(
        f,
        f"{resource}/{doc['id']}/reverse",
        {"effective_date": day, "reason": "Corrección prueba"},
        expected=200,
        version=current["version"],
    )


def account_balance(f, key):
    report = get(f, "ledger/trial_balance")
    assert report["balanced"] and Decimal(report["total_debit"]) == Decimal(report["total_credit"])
    return next(Decimal(row["balance"]) for row in report["accounts"] if row["account_id"] == f[key]["id"])


def test_purchase_order_partial_invoice_payment_and_reversal(trade):
    f = trade
    order = request(f, "purchase_orders", commercial(f, quantity="2", reference="OC-EXACT"))
    order = request(f, f"purchase_orders/{order['id']}/issue", {}, expected=200, version=order["version"])
    assert order["status"] == "issued" and Decimal(order["total"]) == Decimal("238")
    assert not Posting.objects.exists()
    data = commercial(f, quantity="1", purchase_order_id=order["id"], reference="FACT-ABC")
    data["lines"][0]["purchase_order_line_id"] = order["lines"][0]["id"]
    p = request(f, "purchase_invoices", data)
    p = request(f, f"purchase_invoices/{p['id']}/post", {}, expected=200, version=p["version"])
    assert p["payment_status"] == "unpaid" and Decimal(p["total"]) == Decimal("119")
    assert Decimal(p["outstanding"]) == Decimal(119)
    assert (
        account_balance(f, "cost") == 100
        and account_balance(f, "tax") == 19
        and account_balance(f, "payable") == -119
    )
    order = get(f, f"purchase_orders/{order['id']}")
    assert order["billing_status"] == "partial" and Decimal(order["lines"][0]["billed_quantity"]) == 1
    assert order["version"] == 3
    request(f, f"purchase_orders/{order['id']}/cancel", {}, expected=400, version=order["version"])
    partial = post_cash(f, cash(f, invoice_doc=p, amount="60"))
    p = get(f, f"purchase_invoices/{p['id']}")
    assert p["payment_status"] == "partial" and Decimal(p["outstanding"]) == 59 and p["version"] == 3
    assert account_balance(f, "payable") == -59 and account_balance(f, "cash") == -60
    request(
        f,
        f"purchase_invoices/{p['id']}/reverse",
        {"effective_date": "2026-12-25", "reason": "X"},
        expected=400,
        version=p["version"],
    )
    final = post_cash(f, cash(f, invoice_doc=p, amount="59"))
    p = get(f, f"purchase_invoices/{p['id']}")
    assert p["payment_status"] == "paid" and Decimal(p["outstanding"]) == 0
    assert account_balance(f, "payable") == 0 and account_balance(f, "cash") == -119
    assert f["client"].get(url(f, "purchase_invoices"), {"reference": "FACT-ABC"}).json()["count"] == 1
    assert f["client"].get(url(f, "purchase_invoices"), {"reference": "fact-abc"}).json()["count"] == 0
    assert (
        DomainEvent.objects.filter(
            event_type="purchase_invoice_balance_changed", aggregate_id=p["id"]
        ).count()
        == 2
    )
    reverse(f, "payments", final)
    reverse(f, "payments", partial)
    reverse(f, "purchase_invoices", p)
    assert all(account_balance(f, key) == 0 for key in ("cost", "tax", "payable", "cash"))
    assert get(f, f"purchase_orders/{order['id']}")["billing_status"] == "pending"
    order = get(f, f"purchase_orders/{order['id']}")
    request(f, f"purchase_orders/{order['id']}/cancel", {}, expected=200, version=order["version"])
    assert Posting.objects.count() == 6


def test_sale_tax_inclusive_partial_and_advance_application(trade):
    f = trade
    sale = invoice(f, sale=True, price="119", amount_includes_tax=True, reference="FV-EXACT")
    assert Decimal(sale["subtotal"]) == 100 and Decimal(sale["tax_total"]) == 19
    assert account_balance(f, "receivable") == 119 and account_balance(f, "revenue") == -100
    receipt = post_cash(f, cash(f, sale=True, invoice_doc=sale, amount="40", advance="20"), sale=True)
    assert Decimal(receipt["available_advance"]) == 20
    sale = get(f, f"sales_invoices/{sale['id']}")
    assert Decimal(sale["outstanding"]) == 79
    assert account_balance(f, "cash") == 60 and account_balance(f, "receivable") == 59
    apply_doc = cash(
        f, sale=True, invoice_doc=sale, amount="20", bank_account_id=None, advance_from_id=receipt["id"]
    )
    applied = post_cash(f, apply_doc, sale=True)
    assert Decimal(applied["total"]) == 20
    assert Decimal(get(f, f"receipts/{receipt['id']}")["available_advance"]) == 0
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["outstanding"]) == 59
    assert account_balance(f, "cash") == 60 and account_balance(f, "receivable") == 59
    receipt_current = get(f, f"receipts/{receipt['id']}")
    request(
        f,
        f"receipts/{receipt['id']}/reverse",
        {"effective_date": "2026-12-25", "reason": "X"},
        expected=400,
        version=receipt_current["version"],
    )
    reverse(f, "receipts", applied)
    reverse(f, "receipts", receipt)
    reverse(f, "sales_invoices", sale)
    assert (
        account_balance(f, "cash") == account_balance(f, "receivable") == account_balance(f, "revenue") == 0
    )


def test_overbilling_overallocation_and_closed_period(trade):
    f = trade
    order = request(f, "purchase_orders", commercial(f))
    order = request(f, f"purchase_orders/{order['id']}/issue", {}, expected=200, version=order["version"])
    data = commercial(f, quantity="2", purchase_order_id=order["id"])
    data["lines"][0]["purchase_order_line_id"] = order["lines"][0]["id"]
    p = request(f, "purchase_invoices", data)
    request(f, f"purchase_invoices/{p['id']}/post", {}, expected=400, version=p["version"])
    assert not Posting.objects.exists()
    sale = invoice(f, sale=True)
    x = cash(f, sale=True, invoice_doc=sale, amount="120")
    request(f, f"receipts/{x['id']}/post", {}, expected=400, version=x["version"])
    assert Posting.objects.count() == 1
    request(f, f"ledger/periods/{f['period']['id']}/close", {}, expected=200, version=f["period"]["version"])
    y = cash(f, sale=True, invoice_doc=sale, amount="10")
    request(f, f"receipts/{y['id']}/post", {}, expected=400, version=y["version"])
    request(
        f,
        f"sales_invoices/{sale['id']}/reverse",
        {"effective_date": "2026-12-25", "reason": "X"},
        expected=400,
        version=sale["version"],
    )
    assert Posting.objects.count() == 1


def test_foreign_currency_settlement_realizes_exchange_difference(trade):
    f = trade
    foreign = f["request"]("currencies", {"currency_code": "USD"})
    f["request"](
        "currencies/rates",
        {"currency_id": foreign["id"], "effective_date": "2026-12-01", "rate_to_base": "4000"},
    )
    f["request"](
        "currencies/rates",
        {"currency_id": foreign["id"], "effective_date": "2026-12-20", "rate_to_base": "4100"},
    )
    account = f["request"](
        "ledger/accounts",
        {"code": "1110", "name": "Banco USD", "group_id": f["asset"]["id"], "role": "bank_cash"},
    )
    bank = f["request"](
        "bank_and_cash_accounts",
        {"code": "USD", "name": "Banco USD", "account_id": account["id"], "currency_id": foreign["id"]},
    )
    setting = get(f, "business_settings")["results"][0]
    request(
        f,
        f"business_settings/{setting['id']}",
        {"exchange_difference_account_id": f["revenue"]["id"]},
        method="patch",
        expected=200,
        version=setting["version"],
    )
    sale = invoice(f, sale=True, price="100", tax=False, currency_id=foreign["id"])
    assert Decimal(sale["total_base"]) == 400000 and Decimal(sale["exchange_rate"]) == 4000
    receipt = post_cash(
        f,
        cash(
            f,
            sale=True,
            invoice_doc=sale,
            amount="100",
            bank_account_id=bank["id"],
            currency_id=foreign["id"],
        ),
        sale=True,
    )
    assert Decimal(receipt["total_base"]) == 410000
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["outstanding_base"]) == 0
    p = Posting.objects.get(pk=receipt["posting_id"])
    assert (
        sum(line.debit_base for line in p.lines.all())
        == sum(line.credit_base for line in p.lines.all())
        == 410000
    )
    assert p.lines.filter(account_id=f["revenue"]["id"], credit_base=10000).exists()
    reverse(f, "receipts", receipt)
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["outstanding_base"]) == 400000


def test_concurrent_allocations_do_not_overpay(trade):
    f = trade
    p = invoice(f, tax=False)
    a, b = [cash(f, invoice_doc=p, amount="70") for _ in range(2)]
    barrier = Barrier(2)

    def run(doc):
        close_old_connections()
        c = APIClient()
        c.force_login(f["user"])
        barrier.wait(timeout=10)
        try:
            return c.post(
                url(f, f"payments/{doc['id']}/post"), {}, format="json", HTTP_IF_MATCH='"1"'
            ).status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, [a, b]))
    assert sorted(results) == [200, 400]
    assert Decimal(get(f, f"purchase_invoices/{p['id']}")["outstanding"]) == 30
    assert Posting.objects.count() == 2


def test_rollback_cash_posting_events_sequence_and_allocations(trade, monkeypatch):
    from apps.common import cash_services

    f = trade
    p = invoice(f)
    payment = cash(f, invoice_doc=p, amount="20")
    WebhookSubscription.objects.create(
        business=f["business"],
        name="Tesorería",
        url="https://example.invalid/webhook",
        secret="fixture",
        event_types=["payment_posted", "purchase_invoice_balance_changed"],
    )
    assert WebhookDelivery.objects.count() == 0
    counts = (
        Posting.objects.count(),
        AccountingSource.objects.count(),
        DomainEvent.objects.count(),
        AuditEntry.objects.count(),
    )
    next_value = DocumentSequence.objects.get(business=f["business"], kind="payment").next_value

    def fail(*args, **kwargs):
        raise RuntimeError("Injected after ledger")

    monkeypatch.setattr(cash_services, "publish_related", fail)
    with pytest.raises(RuntimeError, match="Injected"):
        f["client"].post(url(f, f"payments/{payment['id']}/post"), {}, format="json", HTTP_IF_MATCH='"1"')
    assert counts == (
        Posting.objects.count(),
        AccountingSource.objects.count(),
        DomainEvent.objects.count(),
        AuditEntry.objects.count(),
    )
    assert DocumentSequence.objects.get(business=f["business"], kind="payment").next_value == next_value
    assert PaymentAllocation.objects.get(document_id=payment["id"]).base_amount == 0
    assert WebhookDelivery.objects.count() == 0
    assert get(f, f"payments/{payment['id']}")["status"] == "draft"
    assert Decimal(get(f, f"purchase_invoices/{p['id']}")["outstanding"]) == 119


def test_database_guards_and_idempotency(trade):
    f = trade
    data = commercial(f, sale=True, reference="IDEMP")
    first = request(f, "sales_invoices", data, HTTP_IDEMPOTENCY_KEY="same")
    assert request(f, "sales_invoices", data, HTTP_IDEMPOTENCY_KEY="same") == first
    request(
        f, "sales_invoices", {**data, "reference": "DIFFERENT"}, HTTP_IDEMPOTENCY_KEY="same", expected=409
    )
    assert SalesInvoice.objects.count() == 1
    sale = request(f, f"sales_invoices/{first['id']}/post", {}, expected=200, version=first["version"])
    with pytest.raises(IntegrityError), transaction.atomic():
        SalesInvoice.objects.filter(pk=sale["id"]).update(total=Decimal(1))
    with pytest.raises(IntegrityError), transaction.atomic():
        SalesInvoice.objects.get(pk=sale["id"]).lines.update(quantity=Decimal(5))
    other_currency = BusinessCurrency.objects.get(business=f["other"], currency_id="COP")
    with pytest.raises(IntegrityError), transaction.atomic():
        PurchaseOrder.objects.create(business=f["business"], currency=other_currency)
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["total"]) == 119


def test_database_rejects_inconsistent_allocation_at_commit(trade, monkeypatch):
    from apps.common import cash_services

    f = trade
    p = invoice(f)
    payment = cash(f, invoice_doc=p, amount="20")
    original = cash_services.cash_posting_lines

    def inconsistent(document, spec, lines, allocations):
        entries = original(document, spec, lines, allocations)
        PaymentAllocation.objects.filter(document=document).update(base_amount=Decimal("21"))
        return entries

    monkeypatch.setattr(cash_services, "cash_posting_lines", inconsistent)
    # The service builds a balanced posting, but the allocation no longer matches it at COMMIT.
    result = f["client"].post(
        url(f, f"payments/{payment['id']}/post"), {}, format="json", HTTP_IF_MATCH='"1"'
    )
    assert result.status_code == 409, result.content
    assert Posting.objects.count() == 1
    assert PaymentAllocation.objects.get(document_id=payment["id"]).base_amount == 0
    assert Decimal(get(f, f"purchase_invoices/{p['id']}")["outstanding"]) == 119


def test_withholding_discounts_direct_cash_and_bank_statement(trade):
    f = trade
    order_data = commercial(f, quantity="2", withholding_percent="10")
    order_data["lines"][0]["discount_percent"] = "10"
    order = request(f, "purchase_orders", order_data)
    order = request(f, f"purchase_orders/{order['id']}/issue", {}, expected=200, version=order["version"])
    assert tuple(Decimal(order[key]) for key in ("subtotal", "tax_total", "withholding_total", "total")) == (
        Decimal(180),
        Decimal("34.2"),
        Decimal("21.42"),
        Decimal("192.78"),
    )
    data = commercial(
        f, purchase_order_id=order["id"], withholding_percent="10", withholding_account_id=f["tax"]["id"]
    )
    data["lines"][0].update(purchase_order_line_id=order["lines"][0]["id"], discount_percent="10")
    draft_invoice = request(f, "purchase_invoices", data)
    posted = request(
        f, f"purchase_invoices/{draft_invoice['id']}/post", {}, expected=200, version=draft_invoice["version"]
    )
    assert Decimal(posted["total"]) == Decimal("96.39")
    assert Decimal(posted["withholding_total"]) == Decimal("10.71")
    direct = cash(
        f, lines=[{"account_id": f["cost"]["id"], "description": "Gasto directo", "amount": "25.00"}]
    )
    post_cash(f, direct)
    payment = post_cash(f, cash(f, invoice_doc=posted, amount="96.39"))
    bank_url = url(f, f"bank_and_cash_accounts/{f['bank']['id']}/statement")
    statement = f["client"].get(
        bank_url, {"date_from": "2026-12-20", "date_to": "2026-12-20", "page_size": 1}
    )
    assert statement.status_code == 200, statement.content
    data = statement.json()
    assert data["count"] == 2 and len(data["results"]) == 1 and data["next"]
    assert Decimal(data["opening"]) == 0 and Decimal(data["outflow"]) == Decimal("121.39")
    assert Decimal(data["closing"]) == Decimal("-121.39")
    reverse(f, "payments", payment, "2026-12-25")
    after = f["client"].get(bank_url, {"date_from": "2026-12-25", "date_to": "2026-12-31"}).json()
    assert Decimal(after["opening"]) == Decimal("-121.39")
    assert Decimal(after["inflow"]) == Decimal("96.39") and Decimal(after["closing"]) == -25


def test_reverse_charge_and_full_withholding_invoice(trade):
    f = trade
    setting = get(f, "business_settings")["results"][0]
    contra = f["request"](
        "ledger/accounts",
        {"code": "1310", "name": "IVA descontable", "group_id": f["asset"]["id"], "role": "tax"},
    )
    request(
        f,
        f"business_settings/{setting['id']}",
        {"reverse_charge_account_id": contra["id"]},
        method="patch",
        expected=200,
        version=setting["version"],
    )
    code = f["request"]("taxes/codes", {"code": "INV", "name": "Inversión"})
    f["request"](
        "taxes/rates",
        {
            "tax_code_id": code["id"],
            "effective_date": "2026-12-01",
            "mode": "standard",
            "reverse_charge": True,
            "components": [{"name": "IVA", "percentage": "19", "account_id": contra["id"]}],
        },
    )
    request(
        f,
        f"business_settings/{setting['id']}",
        {"reverse_charge_account_id": f["tax"]["id"]},
        method="patch",
        expected=200,
        version=setting["version"] + 1,
    )
    data = commercial(f, tax=False)
    data["lines"][0]["tax_code_id"] = code["id"]
    draft_invoice = request(f, "purchase_invoices", data)
    posted = request(
        f, f"purchase_invoices/{draft_invoice['id']}/post", {}, expected=200, version=draft_invoice["version"]
    )
    assert Decimal(posted["total"]) == 100 and Decimal(posted["tax_total"]) == 19
    assert account_balance(f, "payable") == -100
    assert account_balance(f, "tax") == -19
    sale = invoice(f, sale=True, tax=False, withholding_percent="100", withholding_account_id=contra["id"])
    assert Decimal(sale["total"]) == Decimal(sale["total_base"]) == 0
    assert sale["payment_status"] == "paid"
    assert account_balance(f, "receivable") == 0


def test_backdated_receipt_cannot_overallocate_historical_balance(trade):
    f = trade
    sale = invoice(f, sale=True, tax=False)
    first = post_cash(f, cash(f, sale=True, invoice_doc=sale, amount="80"), sale=True)
    reverse(f, "receipts", first, "2026-12-25")
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["outstanding"]) == 100
    backdated = cash(f, sale=True, invoice_doc=sale, amount="100", document_date="2026-12-21")
    request(f, f"receipts/{backdated['id']}/post", {}, expected=409, version=backdated["version"])
    assert get(f, f"receipts/{backdated['id']}")["status"] == "draft"
    correct = cash(f, sale=True, invoice_doc=sale, amount="100", document_date="2026-12-25")
    post_cash(f, correct, sale=True)
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["outstanding"]) == 0


def test_automatic_reference_preserves_existing_custom_prefix(trade):
    f = trade
    DocumentSequence.objects.filter(business=f["business"], kind="sales_invoice").delete()
    DocumentSequence.objects.filter(business=f["business"], kind="journal_entry").update(prefix="FV-")
    sale = invoice(f, sale=True)
    assert sale["reference"] == "FV2-000001"
    assert DocumentSequence.objects.get(business=f["business"], kind="journal_entry").prefix == "FV-"


def test_accounting_list_query_count_and_balances(trade, django_assert_max_num_queries):
    f = trade
    first = invoice(f, sale=True, reference="LIST-1", tax=False)
    second = invoice(f, sale=True, reference="LIST-2", tax=False)
    third = invoice(f, sale=True, reference="LIST-3", tax=False)
    receipt = post_cash(f, cash(f, sale=True, invoice_doc=first, amount="40"), sale=True)
    reversed_invoice = reverse(f, "sales_invoices", second)
    advance = post_cash(f, cash(f, sale=True, advance="60"), sale=True)

    # The query budget stays bounded independent of the number of rows in the page.
    with django_assert_max_num_queries(12):
        invoices = get(f, "sales_invoices")["results"]
    with django_assert_max_num_queries(15):
        receipts = get(f, "receipts")["results"]

    by_id = {row["id"]: row for row in invoices}
    assert by_id[first["id"]]["posting_id"] == first["posting_id"]
    assert Decimal(by_id[first["id"]]["allocated"]) == Decimal("40")
    assert Decimal(by_id[first["id"]]["outstanding"]) == Decimal("60")
    assert by_id[second["id"]]["reversal_id"] == reversed_invoice["reversal_id"]
    assert by_id[third["id"]]["payment_status"] == "unpaid"
    cash_by_id = {row["id"]: row for row in receipts}
    assert cash_by_id[receipt["id"]]["posting_id"] == receipt["posting_id"]
    assert Decimal(cash_by_id[advance["id"]]["available_advance"]) == Decimal("60")


def test_p1_quote_to_sales_order_partial_invoice_and_work_queue(trade):
    f = trade
    sales = commercial(f, sale=True, reference="CV-STRICT", quantity="3", price="100")
    quote = request(f, "sales_quotes", {**sales, "expected_date": "2026-12-31"})
    quote = request(f, f"sales_quotes/{quote['id']}/issue", {}, expected=200, version=quote["version"])
    assert quote["status"] == "issued" and Decimal(quote["total"]) == Decimal("357")
    assert get(f, "sales_quotes")["count"] == 1
    work = get(f, "commercial_work")
    assert next(r for r in work if r["resource"] == "sales_quotes")["count"] == 1
    order = request(f, "sales_orders", {
        **sales, "reference": "OV-STRICT", "quote_id": quote["id"],
    })
    order = request(f, f"sales_orders/{order['id']}/issue", {}, expected=200, version=order["version"])
    assert order["billing_status"] == "pending" and order["quote_id"] == quote["id"]
    assert f["client"].get(url(f, "sales_orders"), {"quote_id": quote["id"]}).json()["count"] == 1
    work = get(f, "commercial_work")
    assert next(r for r in work if r["resource"] == "sales_quotes")["count"] == 0
    assert next(r for r in work if r["resource"] == "sales_orders")["count"] == 1
    assert Posting.objects.filter(business=f["business"]).count() == 0
    assert request(f, f"sales_quotes/{quote['id']}/cancel", {}, expected=400, version=quote["version"])

    def linked(quantity, reference):
        payload = commercial(f, sale=True, reference=reference, quantity=quantity, price="100")
        payload["sales_order_id"] = order["id"]
        payload["lines"][0]["sales_order_line_id"] = order["lines"][0]["id"]
        return request(f, "sales_invoices", payload)

    draft = linked("2", "FV-STRICT-1")
    first = request(f, f"sales_invoices/{draft['id']}/post", {}, expected=200, version=draft["version"])
    assert Decimal(first["total"]) == Decimal("238")
    current = get(f, f"sales_orders/{order['id']}")
    assert current["billing_status"] == "partial"
    assert Decimal(current["lines"][0]["remaining_quantity"]) == 1
    assert f["client"].get(url(f, "sales_orders"), {"workflow": "open"}).json()["count"] == 1
    assert f["client"].get(url(f, "sales_invoices"), {"sales_order_id": order["id"]}).json()["count"] == 1
    assert Posting.objects.filter(business=f["business"]).count() == 1

    excess = linked("2", "FV-STRICT-EXCESS")
    request(f, f"sales_invoices/{excess['id']}/post", {}, expected=400, version=excess["version"])
    assert Posting.objects.filter(business=f["business"]).count() == 1
    remaining = linked("1", "FV-STRICT-2")
    last = request(f, f"sales_invoices/{remaining['id']}/post", {}, expected=200, version=remaining["version"])
    assert get(f, f"sales_orders/{order['id']}")["billing_status"] == "billed"
    assert f["client"].get(url(f, "sales_orders"), {"workflow": "open"}).json()["count"] == 0
    reverse(f, "sales_invoices", last)
    assert get(f, f"sales_orders/{order['id']}")["billing_status"] == "partial"
    assert f["client"].get(url(f, "sales_orders"), {"workflow": "open"}).json()["count"] == 1
    assert f["client"].get(url(f, "search"), {"reference": "OV-STRICT"}).json()["count"] == 1
    assert f["client"].get(url(f, "search"), {"reference": "ov-strict"}).json()["count"] == 0


def test_p1_purchase_quote_and_database_invariants(trade):
    f = trade
    quote = request(f, "purchase_quotes", commercial(f, reference="CQ-1", quantity="2"))
    quote = request(f, f"purchase_quotes/{quote['id']}/issue", {}, expected=200, version=quote["version"])
    order = request(f, "purchase_orders", {
        **commercial(f, reference="OC-CQ", quantity="2"), "quote_id": quote["id"],
    })
    order = request(f, f"purchase_orders/{order['id']}/issue", {}, expected=200, version=order["version"])
    assert order["quote_id"] == quote["id"]
    assert Posting.objects.filter(business=f["business"]).count() == 0
    from apps.purchase_quotes.models import PurchaseQuote, PurchaseQuoteLine

    with pytest.raises(IntegrityError), transaction.atomic():
        PurchaseQuoteLine.objects.filter(document_id=quote["id"]).update(quantity=Decimal("99"))
    with pytest.raises(IntegrityError), transaction.atomic():
        PurchaseQuote.objects.filter(pk=quote["id"]).update(status="cancelled", version=quote["version"] + 1)
    request(f, f"purchase_orders/{order['id']}/cancel", {}, expected=200, version=order["version"])
    result = request(f, f"purchase_quotes/{quote['id']}/cancel", {}, expected=200, version=quote["version"])
    assert result["status"] == "cancelled"


def test_p1_document_attachments_deduplication_permission_and_integrity(trade):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from apps.attachments.models import Attachment, StoredFile
    from apps.businesses.models import BusinessMembership, MembershipModule, Role
    from apps.customers.models import Customer
    from apps.users.models import User

    f = trade
    draft = request(f, "sales_invoices", commercial(f, sale=True, reference="FV-ATTACH"))
    content = b"Documento de respaldo controlado"

    def send(document_id=draft["id"], filename="soporte.txt"):
        return f["client"].post(url(f, "attachments"), {
            "document_resource": "sales_invoices",
            "document_id": document_id,
            "file": SimpleUploadedFile(filename, content, content_type="text/plain"),
        }, format="multipart")

    response = send()
    assert response.status_code == 201, response.content
    row = response.json()
    assert row["size"] == len(content) and row["can_remove"]
    assert send().json()["id"] == row["id"]
    second = send(filename="copia.txt").json()
    assert StoredFile.objects.filter(business=f["business"]).count() == 1
    assert Attachment.objects.filter(business=f["business"]).count() == 2
    download = f["client"].get(url(f, f"attachments/{row['id']}/download"))
    assert download.status_code == 200 and b"".join(download.streaming_content) == content
    assert download["Cache-Control"] == "private, no-store"
    with pytest.raises(IntegrityError), transaction.atomic():
        StoredFile.objects.filter(business=f["business"]).update(content=b"Corrupto")
    assert send(document_id=str(Customer.objects.create(business=f["other"], name="Ajeno").pk)).status_code == 404
    request(f, f"sales_invoices/{draft['id']}", method="delete", expected=409, version=draft["version"])

    reader = User.objects.create_user("p1_reader")
    membership = BusinessMembership.objects.create(
        business=f["business"], user=reader, role=Role.VIEWER, all_modules=False,
    )
    MembershipModule.objects.create(membership=membership, code="attachments")
    MembershipModule.objects.create(membership=membership, code="audit")
    client = APIClient()
    client.force_authenticate(reader)
    assert request(f, "attachments", method="get", expected=200, client=client)["count"] == 0
    assert client.get(url(f, f"attachments/{row['id']}/download")).status_code == 404
    assert request(f, "audit", method="get", expected=200, client=client)["count"] == 0
    MembershipModule.objects.create(membership=membership, code="sales_invoices")
    assert request(f, "attachments", method="get", expected=200, client=client)["count"] == 2
    assert client.get(url(f, f"attachments/{row['id']}/download")).status_code == 200
    request(f, f"attachments/{row['id']}", method="delete", expected=403, version=row["version"], client=client)
    request(f, f"attachments/{row['id']}", method="delete", expected=204, version=row["version"])
    assert StoredFile.objects.filter(business=f["business"]).count() == 1
    request(f, f"attachments/{second['id']}", method="delete", expected=204, version=second["version"])
    assert not StoredFile.objects.filter(business=f["business"]).exists()
    request(f, f"sales_invoices/{draft['id']}", method="delete", expected=204, version=draft["version"])
