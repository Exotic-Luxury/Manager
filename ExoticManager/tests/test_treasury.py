from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from django.core.management import call_command
from django.db import IntegrityError, close_old_connections, transaction
from rest_framework.test import APIClient
from test_documents import get, request
from test_finance import draft, finance, post  # noqa: F401

from apps.bank_reconciliations.models import BankReconciliation, ReconciliationLine
from apps.inter_account_transfers.models import InterAccountTransfer
from apps.ledger.models import Posting, PostingLine

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def treasury(finance):  # noqa: F811
    f = finance
    f["from_bank"] = request(
        f,
        "bank_and_cash_accounts",
        {"code": "A", "name": "Banco A", "account_id": f["cash"]["id"], "currency_id": str(f["base"].pk)},
    )
    f["second_account"] = request(
        f,
        "ledger/accounts",
        {"code": "1120", "name": "Banco B", "group_id": f["asset"]["id"], "role": "bank_cash"},
    )
    f["to_bank"] = request(
        f,
        "bank_and_cash_accounts",
        {
            "code": "B",
            "name": "Banco B",
            "account_id": f["second_account"]["id"],
            "currency_id": str(f["base"].pk),
        },
    )
    return f


def transfer(f, amount="30", day="2026-12-20", **extra):
    return request(
        f,
        "inter_account_transfers",
        {
            "reference": "TR-EXACT",
            "document_date": day,
            "from_bank_id": f["from_bank"]["id"],
            "to_bank_id": f["to_bank"]["id"],
            "sent_amount": amount,
            "received_amount": amount,
            **extra,
        },
    )


def action(f, resource, row, operation, data=None, expected=200, **kwargs):
    return request(
        f, f"{resource}/{row['id']}/{operation}", data, version=row["version"], expected=expected, **kwargs
    )


def reconcile(f, statement, day, bank=None, reference="REC-EXACT"):
    return request(
        f,
        "bank_reconciliations",
        {
            "reference": reference,
            "bank_account_id": (bank or f["from_bank"])["id"],
            "statement_date": day,
            "statement_balance": statement,
        },
    )


def movements(f, rec):
    return get(f, f"bank_reconciliations/{rec['id']}/movements")["results"]


def select(f, rec, lines, cleared=True, expected=200):
    return action(
        f,
        "bank_reconciliations",
        rec,
        "selection",
        {"posting_line_ids": [line["id"] for line in lines], "is_cleared": cleared},
        expected=expected,
    )


def statement(f, bank):
    return get(f, f"bank_and_cash_accounts/{bank['id']}/statement")


def test_transfer_reconciliation_pending_and_later_clear(treasury):
    f = treasury
    assert post(f, draft(f, "100", "100")).status_code == 200
    doc = action(f, "inter_account_transfers", transfer(f), "post")
    assert Decimal(doc["sent_base"]) == Decimal(doc["received_base"]) == 30
    assert Decimal(statement(f, f["from_bank"])["closing"]) == 70
    assert Decimal(statement(f, f["to_bank"])["closing"]) == 30
    assert get(f, "inter_account_transfers")["count"] == 1
    for value, count in [("TR-EXACT", 1), ("tr-exact", 0), ("TR", 0)]:
        response = f["client"].get(
            f"/api/v1/businesses/{f['business'].pk}/inter_account_transfers/", {"reference": value}
        )
        assert response.json()["count"] == count
    rec = reconcile(f, "100", "2026-12-20")
    rows = movements(f, rec)
    assert len(rows) == 2
    assert Decimal(rec["totals"]["difference"]) == 100
    action(f, "bank_reconciliations", rec, "confirm", expected=400)
    rec = select(f, rec, [row for row in rows if Decimal(row["debit"]) == 100])
    assert Decimal(rec["totals"]["difference"]) == 0
    assert Decimal(rec["totals"]["book_balance"]) == 70
    assert Decimal(rec["totals"]["pending_withdrawals"]) == 30
    rec = action(f, "bank_reconciliations", rec, "confirm")
    assert rec["status"] == "posted"
    assert ReconciliationLine.objects.filter(document_id=rec["id"]).count() == 2
    with pytest.raises(IntegrityError), transaction.atomic():
        ReconciliationLine.objects.filter(document_id=rec["id"]).update(is_cleared=False)
    with pytest.raises(IntegrityError), transaction.atomic():
        BankReconciliation.objects.filter(pk=rec["id"]).delete()
    action(f, "inter_account_transfers", transfer(f), "post", expected=400)
    rec2 = reconcile(f, "70", "2026-12-21", reference="REC-NEXT")
    rows2 = movements(f, rec2)
    assert sum(row["previously_cleared"] for row in rows2) == 1
    assert sum(row["is_cleared"] for row in rows2) == 1
    select(f, rec2, [row for row in rows2 if row["previously_cleared"]], False, expected=400)
    rec2 = select(f, rec2, [row for row in rows2 if not row["is_cleared"]])
    rec2 = action(f, "bank_reconciliations", rec2, "confirm")
    action(f, "bank_reconciliations", rec, "reverse", {"reason": "Corrección"}, expected=400)
    action(f, "bank_reconciliations", rec2, "reverse", {"reason": "Corrección"})
    action(f, "bank_reconciliations", rec, "reverse", {"reason": "Corrección"})
    # After reopening the extract, the original transfer can be reversed without losing history.
    reversed_doc = action(
        f, "inter_account_transfers", doc, "reverse", {"effective_date": "2026-12-21", "reason": "Corrección"}
    )
    assert reversed_doc["reversal_id"] and Decimal(statement(f, f["from_bank"])["closing"]) == 100
    assert Decimal(statement(f, f["to_bank"])["closing"]) == 0
    assert get(f, "ledger/trial_balance")["balanced"]
    call_command("verify_ledger", business_id=f["business"].pk)
    call_command("verify_treasury", business_id=f["business"].pk)


def test_transfer_foreign_exchange_and_validation(treasury):
    f = treasury
    usd = request(f, "currencies", {"currency_code": "USD"})
    request(
        f,
        "currencies/rates",
        {"currency_id": usd["id"], "effective_date": "2026-12-01", "rate_to_base": "4000"},
    )
    foreign = request(
        f,
        "ledger/accounts",
        {"code": "1125", "name": "Dólares", "group_id": f["asset"]["id"], "role": "bank_cash"},
    )
    bank = request(
        f,
        "bank_and_cash_accounts",
        {"code": "USD", "name": "Banco USD", "account_id": foreign["id"], "currency_id": usd["id"]},
    )
    doc = transfer(f, amount="40500", to_bank_id=bank["id"], received_amount="10")
    action(f, "inter_account_transfers", doc, "post", expected=400)
    assert not Posting.objects.filter(business=f["business"]).exists()
    settings = get(f, "business_settings")["results"][0]
    # Settings endpoint is a singleton and requires optimistic versioning.
    request(
        f,
        f"business_settings/{settings['id']}",
        {"exchange_difference_account_id": f["cost"]["id"]},
        method="patch",
        version=settings["version"],
        expected=200,
    )
    doc = action(f, "inter_account_transfers", doc, "post")
    assert Decimal(doc["received_base"]) == 40000 and Decimal(doc["sent_base"]) == 40500
    p = Posting.objects.get(pk=doc["posting_id"])
    assert p.lines.count() == 3 and p.lines.get(account_id=f["cost"]["id"]).debit_base == 500
    with pytest.raises(IntegrityError), transaction.atomic():
        InterAccountTransfer.objects.filter(pk=doc["id"]).update(sent_amount=1)
    assert get(f, "ledger/trial_balance")["balanced"]
    action(
        f, "inter_account_transfers", doc, "reverse", {"effective_date": "2026-12-21", "reason": "Anulación"}
    )
    assert Decimal(statement(f, bank)["closing"]) == 0
    call_command("verify_ledger", business_id=f["business"].pk)


def test_no_duplicate_post_or_bypass_reconciliation(treasury):
    f = treasury
    assert post(f, draft(f, "100", "100")).status_code == 200
    doc = transfer(f)
    barrier = Barrier(2)

    def submit():
        close_old_connections()
        client = APIClient()
        client.force_login(f["user"])
        barrier.wait(timeout=10)
        response = client.post(
            f"/api/v1/businesses/{f['business'].pk}/inter_account_transfers/{doc['id']}/post/",
            {},
            format="json",
            HTTP_IF_MATCH=f'"{doc["version"]}"',
        )
        close_old_connections()
        return response.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(lambda _: submit(), range(2))) == [200, 412]
    rec = reconcile(f, "70", "2026-12-20")
    other_line = PostingLine.objects.get(account_id=f["second_account"]["id"])
    select(f, rec, [{"id": str(other_line.pk)}], expected=400)
    with pytest.raises(IntegrityError), transaction.atomic():
        BankReconciliation.objects.filter(pk=rec["id"]).update(status="posted", version=rec["version"] + 1)
    rec = select(f, rec, movements(f, rec))
    assert action(f, "bank_reconciliations", rec, "confirm")["status"] == "posted"
    assert Posting.objects.filter(business=f["business"]).count() == 2
    # Replays on a cut-off date fail atomically even for unrelated journal document endpoints.
    assert post(f, draft(f, "10", "10")).status_code == 400
    assert Posting.objects.filter(business=f["business"]).count() == 2


def test_treasury_draft_retry_permissions_and_delete(treasury):
    f = treasury
    data = {
        "reference": "IDEMPOTENT",
        "document_date": "2026-12-20",
        "from_bank_id": f["from_bank"]["id"],
        "to_bank_id": f["to_bank"]["id"],
        "sent_amount": "20",
        "received_amount": "20",
    }
    first = request(f, "inter_account_transfers", data, HTTP_IDEMPOTENCY_KEY="same-request")
    replay = request(f, "inter_account_transfers", data, HTTP_IDEMPOTENCY_KEY="same-request")
    assert replay["id"] == first["id"]
    request(
        f,
        "inter_account_transfers",
        {**data, "sent_amount": "30"},
        HTTP_IDEMPOTENCY_KEY="same-request",
        expected=409,
    )
    request(f, "inter_account_transfers", {**data, "to_bank_id": f["from_bank"]["id"]}, expected=400)
    request(f, "inter_account_transfers", {**data, "received_amount": "19"}, expected=400)
    request(
        f,
        "inter_account_transfers",
        {**data, "sent_amount": "20.001", "received_amount": "20.001"},
        expected=400,
    )
    assert post(f, draft(f, "100", "100")).status_code == 200
    rec = reconcile(f, "100", "2026-12-20")
    rec = select(f, rec, movements(f, rec))
    request(
        f,
        f"bank_reconciliations/{rec['id']}",
        {"statement_date": "2026-12-21"},
        method="patch",
        version=rec["version"],
        expected=400,
    )
    request(f, f"bank_reconciliations/{rec['id']}", method="delete", version=rec["version"], expected=204)
    assert not ReconciliationLine.objects.filter(document_id=rec["id"]).exists()
    outsider = APIClient()
    from apps.users.models import User

    outsider.force_login(User.objects.get(username="external"))
    request(f, f"inter_account_transfers/{first['id']}", method="get", client=outsider, expected=404)
    request(f, "bank_reconciliations", method="get", client=outsider, expected=404)


def test_manager_treasury_fixture_load_and_replay():
    from pathlib import Path
    from uuid import UUID

    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import load_snapshot
    from apps.users.models import User

    actor = User.objects.create_superuser("treasury_etl", password="test-only-treasury-password")
    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_treasury")
    target = UUID("7dbe921f-42c4-4e2e-aabd-6ac2c578fa04")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", run.reconciliation
    assert run.reconciliation["matches"]
    assert Posting.objects.filter(business_id=target).count() == 2
    assert BankReconciliation.objects.filter(business_id=target, status="posted").count() == 3
    first = BankReconciliation.objects.get(
        business_id=target, bank_account__code="A", statement_date="2026-12-20"
    )
    assert first.statement_balance == 100 and first.book_balance == 70 and first.pending_withdrawals == 30
    latest = BankReconciliation.objects.get(
        business_id=target, bank_account__code="A", statement_date="2026-12-21"
    )
    assert latest.statement_balance == latest.book_balance == 70 and latest.pending_withdrawals == 0
    assert load_snapshot(snapshot, target, actor).pk == run.pk
    assert ReconciliationLine.objects.filter(business_id=target).count() == 5
    call_command("verify_treasury", business_id=target)
