from decimal import Decimal

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from test_documents import account_balance, cash, commercial, get, invoice, post_cash, request
from test_documents import trade as trade  # noqa: F401
from test_finance import finance  # noqa: F401

from apps.credit_notes.models import CreditNote
from apps.debit_notes.models import DebitNote
from apps.ledger.models import Posting

pytestmark = pytest.mark.django_db(transaction=True)


def note(f, *, sale=True, linked=None, price="10", ref="N-EXACT", day="2026-12-20", **extra):
    resource = "credit_notes" if sale else "debit_notes"
    data = commercial(f, sale=sale, reference=ref, price=price, document_date=day, **extra)
    data["invoice_id"] = linked["id"] if linked else None
    return request(f, resource, data)


def post_note(f, doc, *, sale=True, expected=200):
    resource = "credit_notes" if sale else "debit_notes"
    return request(f, f"{resource}/{doc['id']}/post", {}, version=doc["version"], expected=expected)


def reverse(f, resource, doc, day="2026-12-21", expected=200):
    current = get(f, f"{resource}/{doc['id']}")
    return request(
        f,
        f"{resource}/{doc['id']}/reverse",
        {"effective_date": day, "reason": "Corrección"},
        version=current["version"],
        expected=expected,
    )


def portfolio(f, side, day):
    response = f["client"].get(
        f"/api/v1/businesses/{f['business'].pk}/reports/portfolio/", {"side": side, "date_to": day}
    )
    assert response.status_code == 200, response.content
    return response.json()


def test_credit_and_debit_notes_reverse_tax_and_carrying_balance(trade):
    f = trade
    sale = invoice(f, sale=True, reference="FV-1", price="100")
    purchase = invoice(f, sale=False, reference="FC-1", price="100")
    credit = post_note(f, note(f, linked=sale, price="20", ref="NC-1"))
    debit = post_note(f, note(f, sale=False, linked=purchase, price="10", ref="ND-1"), sale=False)
    assert Decimal(credit["total"]) == Decimal("23.8") and Decimal(credit["applied_amount"]) == Decimal(
        "23.8"
    )
    assert Decimal(debit["total"]) == Decimal("11.9") and Decimal(debit["applied_amount"]) == Decimal("11.9")
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["outstanding"]) == Decimal("95.2")
    assert Decimal(get(f, f"purchase_invoices/{purchase['id']}")["outstanding"]) == Decimal("107.1")
    assert account_balance(f, "revenue") == -80 and account_balance(f, "cost") == 90
    assert account_balance(f, "tax") == Decimal("1.9")
    assert account_balance(f, "receivable") == Decimal("95.2") and account_balance(f, "payable") == Decimal(
        "-107.1"
    )
    receipt = post_cash(
        f, cash(f, sale=True, invoice_doc=sale, amount="95.2", document_date="2026-12-21"), sale=True
    )
    assert get(f, f"sales_invoices/{sale['id']}")["payment_status"] == "paid"
    reverse(f, "sales_invoices", sale, expected=400)
    with pytest.raises(IntegrityError), transaction.atomic():
        CreditNote.objects.filter(pk=credit["id"]).update(total=1)
    with pytest.raises(IntegrityError), transaction.atomic():
        DebitNote.objects.filter(pk=debit["id"]).delete()
    reverse(f, "receipts", receipt)
    reverse(f, "credit_notes", credit)
    reverse(f, "debit_notes", debit)
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["outstanding"]) == 119
    assert Decimal(get(f, f"purchase_invoices/{purchase['id']}")["outstanding"]) == 119
    assert account_balance(f, "tax") == 0 and get(f, "ledger/trial_balance")["balanced"]
    call_command("verify_ledger", business_id=f["business"].pk)


def test_unallocated_credit_and_note_exceeding_invoice(trade):
    f = trade
    sale = invoice(f, sale=True, price="10", tax=False)
    posted = post_note(f, note(f, linked=sale, price="15", tax=False))
    assert Decimal(posted["applied_amount"]) == 10 and Decimal(posted["available_credit"]) == 5
    standalone = post_note(f, note(f, linked=None, price="8", tax=False, ref="STANDALONE"))
    assert Decimal(standalone["available_credit"]) == 8 and Decimal(standalone["applied_base"]) == 0
    assert account_balance(f, "receivable") == -13
    report = portfolio(f, "receivable", "2026-12-20")
    assert report["reconciled"] and Decimal(report["net_base"]) == -13
    assert Decimal(report["advances_base"]) == 13
    rows = report["results"] if "results" in report else report["rows"]
    assert {row["row_type"] for row in rows} == {"note"}
    historical = portfolio(f, "receivable", "2026-12-19")
    assert Decimal(historical["outstanding_base"]) == 10 and historical["reconciled"]
    reverse(f, "credit_notes", posted)
    today = portfolio(f, "receivable", "2026-12-21")
    assert (
        Decimal(today["outstanding_base"]) == 10
        and Decimal(today["advances_base"]) == 8
        and today["reconciled"]
    )
    call_command("verify_ledger", business_id=f["business"].pk)


def test_notes_prevent_overallocation_and_direct_source_bypass(trade):
    f = trade
    sale = invoice(f, sale=True, price="100", tax=False)
    doc = post_note(f, note(f, linked=sale, price="60", tax=False))
    bad = cash(f, sale=True, invoice_doc=sale, amount="41")
    request(f, f"receipts/{bad['id']}/post", {}, version=bad["version"], expected=400)
    assert Posting.objects.filter(business=f["business"]).count() == 2
    second_party = request(f, "customers", {"name": "Otro", "control_account_id": f["receivable"]["id"]})
    data = commercial(f, sale=True, party_id=second_party["id"], price="3", reference="INVALID")
    data["invoice_id"] = sale["id"]
    request(f, "credit_notes", data, expected=400)
    with pytest.raises(IntegrityError), transaction.atomic():
        CreditNote.objects.filter(pk=doc["id"]).update(applied_base=Decimal("55"))
    reverse(f, "sales_invoices", sale, expected=400)
    assert get(f, "ledger/trial_balance")["balanced"]


def test_foreign_credit_note_uses_invoice_carrying_rate(trade):
    f = trade
    usd = request(f, "currencies", {"currency_code": "USD"})
    request(
        f,
        "currencies/rates",
        {"currency_id": usd["id"], "effective_date": "2026-12-19", "rate_to_base": "3.25"},
    )
    request(
        f,
        "currencies/rates",
        {"currency_id": usd["id"], "effective_date": "2026-12-20", "rate_to_base": "3.50"},
    )
    f["customer"] = request(
        f,
        f"customers/{f['customer']['id']}",
        {"currency_id": usd["id"]},
        method="patch",
        version=f["customer"]["version"],
        expected=200,
    )
    settings = get(f, "business_settings")["results"][0]
    request(
        f,
        f"business_settings/{settings['id']}",
        {"exchange_difference_account_id": f["cost"]["id"]},
        method="patch",
        version=settings["version"],
        expected=200,
    )
    sale = invoice(f, sale=True, price="100", tax=False, currency_id=usd["id"])
    credit = post_note(f, note(f, linked=sale, price="20", tax=False, currency_id=usd["id"]))
    assert Decimal(credit["total_base"]) == 70 and Decimal(credit["applied_base"]) == 65
    assert Decimal(credit["exchange_difference_base"]) == -5 and account_balance(f, "cost") == -5
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["outstanding_base"]) == 260
    assert portfolio(f, "receivable", "2026-12-20")["reconciled"]
    reverse(f, "credit_notes", credit)
    assert account_balance(f, "cost") == 0 and account_balance(f, "receivable") == 325
    call_command("verify_ledger", business_id=f["business"].pk)


def test_note_migration_against_original_manager():
    from pathlib import Path
    from uuid import UUID

    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import load_snapshot
    from apps.users.models import User

    actor = User.objects.create_superuser("notes_etl", password="test-only-notes-password")
    dataset = read_snapshot(Path(__file__).parent / "fixtures/legacy_notes")
    target = UUID("ef8fe013-1c2e-4af0-ba18-2e2f154651a4")
    run = load_snapshot(dataset, target, actor)
    assert run.status == "reconciled" and run.reconciliation["matches"]
    credit = CreditNote.objects.get(business_id=target)
    debit = DebitNote.objects.get(business_id=target)
    assert credit.total == Decimal("23.8") and debit.total == Decimal("11.9")
    assert credit.applied_amount == credit.total and debit.applied_amount == debit.total
    assert Posting.objects.filter(business_id=target).count() == 4
    assert load_snapshot(dataset, target, actor).pk == run.pk
    call_command("verify_ledger", business_id=target)


def apply(
    f,
    doc,
    *,
    invoice_doc=None,
    bank=None,
    amount="5",
    settlement=None,
    day="2026-12-21",
    sale=True,
    expected=201,
):
    resource = "credit_notes" if sale else "debit_notes"
    return request(
        f,
        f"{resource}/{doc['id']}/apply_credit",
        {
            "effective_date": day,
            "amount": amount,
            "settlement_amount": settlement or amount,
            "invoice_id": invoice_doc["id"] if invoice_doc else None,
            "bank_account_id": bank["id"] if bank else None,
        },
        version=doc["version"],
        expected=expected,
    )


def test_apply_and_refund_credit_preserves_historical_balances(trade):
    f = trade
    sale = invoice(f, sale=True, price="20", tax=False)
    credit = post_note(f, note(f, price="15", tax=False))
    application = apply(f, credit, invoice_doc=sale, amount="10")
    assert application["posting_id"] is None
    current = get(f, f"credit_notes/{credit['id']}")
    assert Decimal(current["available_credit"]) == 5
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["outstanding"]) == 10
    before = portfolio(f, "receivable", "2026-12-20")
    assert Decimal(before["outstanding_base"]) == 20 and Decimal(before["advances_base"]) == 15
    current_report = portfolio(f, "receivable", "2026-12-21")
    assert (
        Decimal(current_report["outstanding_base"]) == 10
        and Decimal(current_report["advances_base"]) == 5
        and current_report["reconciled"]
    )
    refund = apply(f, current, bank=f["bank"], amount="5")
    assert refund["posting_id"] and account_balance(f, "cash") == -5
    current = get(f, f"credit_notes/{credit['id']}")
    assert Decimal(current["available_credit"]) == 0
    reverse(f, "credit_notes", credit, expected=400)
    reverse(f, "sales_invoices", sale, expected=400)
    with pytest.raises(IntegrityError), transaction.atomic():
        CreditNote.objects.get(pk=credit["id"]).applications.filter(pk=refund["id"]).update(amount=1)
    for row in (refund, application):
        current = get(f, f"credit_notes/{credit['id']}")
        request(
            f,
            f"credit_notes/{credit['id']}/reverse_application",
            {"application_id": row["id"], "effective_date": "2026-12-21", "reason": "Corrección"},
            version=current["version"],
            expected=200,
        )
    assert Decimal(get(f, f"credit_notes/{credit['id']}")["available_credit"]) == 15
    assert Decimal(get(f, f"sales_invoices/{sale['id']}")["outstanding"]) == 20
    assert account_balance(f, "cash") == 0
    assert portfolio(f, "receivable", "2026-12-21")["reconciled"]
    call_command("verify_ledger", business_id=f["business"].pk)


def test_credit_application_multicurrency_and_supplier_refund(trade):
    f = trade
    purchase = invoice(f, sale=False, price="30", tax=False)
    debit = post_note(f, note(f, sale=False, linked=None, price="20", tax=False), sale=False)
    applied = apply(f, debit, invoice_doc=purchase, amount="12", sale=False)
    assert applied["posting_id"] is None
    current = get(f, f"debit_notes/{debit['id']}")
    refund = apply(f, current, bank=f["bank"], amount="8", sale=False)
    assert refund["posting_id"] and account_balance(f, "cash") == 8
    assert Decimal(get(f, f"purchase_invoices/{purchase['id']}")["outstanding"]) == 18
    assert portfolio(f, "payable", "2026-12-21")["reconciled"]
    call_command("verify_ledger", business_id=f["business"].pk)


def test_supplier_refund_with_foreign_bank_conversion(trade):
    f = trade
    usd = request(f, "currencies", {"currency_code": "USD"})
    request(
        f, "currencies/rates", {"currency_id": usd["id"], "effective_date": "2026-12-21", "rate_to_base": "4"}
    )
    account = request(
        f,
        "ledger/accounts",
        {"code": "1126", "name": "Banco USD", "group_id": f["asset"]["id"], "role": "bank_cash"},
    )
    bank = request(
        f,
        "bank_and_cash_accounts",
        {"code": "USD", "name": "Banco USD", "account_id": account["id"], "currency_id": usd["id"]},
    )
    settings = get(f, "business_settings")["results"][0]
    request(
        f,
        f"business_settings/{settings['id']}",
        {"exchange_difference_account_id": f["cost"]["id"]},
        method="patch",
        version=settings["version"],
        expected=200,
    )
    debit = post_note(f, note(f, sale=False, price="12", tax=False), sale=False)
    refund = apply(f, debit, bank=bank, amount="10", settlement="2", sale=False)
    assert Decimal(refund["note_base"]) == 10 and Decimal(refund["settlement_base"]) == 8
    assert Decimal(refund["exchange_difference_base"]) == -2
    assert Decimal(get(f, f"debit_notes/{debit['id']}")["available_credit"]) == 2
    assert portfolio(f, "payable", "2026-12-21")["reconciled"]
    p = Posting.objects.get(pk=refund["posting_id"])
    assert p.lines.get(account_id=account["id"]).debit == 2
    call_command("verify_ledger", business_id=f["business"].pk)
    call_command("verify_notes", business_id=f["business"].pk)
