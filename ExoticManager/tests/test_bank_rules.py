from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from django.db import IntegrityError, transaction
from test_documents import get, request, trade  # noqa: F401
from test_finance import finance  # noqa: F401

from apps.bank_and_cash_accounts.models import BankAccount
from apps.bank_rules.models import BankRule, BankStatementRow
from apps.bank_rules.services import allocate, matches
from apps.ledger.models import Posting
from apps.legacy_import.dataset import read_snapshot
from apps.legacy_import.services import load_snapshot
from apps.receipts.models import Receipt
from apps.users.models import User

pytestmark = pytest.mark.django_db(transaction=True)


def test_rule_statement_application_and_recovery(trade):  # noqa: F811
    f = trade
    rule = request(
        f,
        "bank_rules",
        {
            "name": "Abono servicios",
            "direction": "receipt",
            "bank_account_id": f["bank"]["id"],
            "conditions": ["ABONO", "servicio"],
            "amount_matcher": "exact",
            "amount": "100",
            "lines": [
                {"account_id": f["revenue"]["id"], "mode": "percentage", "amount": "70"},
                {"account_id": f["capital"]["id"], "mode": "percentage", "amount": "30"},
            ],
        },
    )
    assert request(
        f,
        "bank_rules",
        {
            "name": "Inválida",
            "direction": "receipt",
            "conditions": ["ABONO"],
            "lines": [{"account_id": f["revenue"]["id"], "mode": "percentage", "amount": "80"}],
        },
        expected=400,
    )
    payload = {
        "bank_account_id": f["bank"]["id"],
        "rows": [
            {
                "external_id": "BANK-01",
                "document_date": "2026-12-19",
                "description": "abono SERVICIO",
                "amount": "100",
            },
            {"external_id": "BANK-02", "document_date": "2026-12-19", "description": "otro", "amount": "100"},
        ],
    }
    rows = request(f, "bank_statement_rows/import_rows", payload)
    assert request(f, "bank_statement_rows/import_rows", payload)[0]["id"] == rows[0]["id"]
    assert request(
        f,
        "bank_statement_rows/import_rows",
        {**payload, "rows": [dict(payload["rows"][0], amount="99")]},
        expected=400,
    )
    assert [v["id"] for v in get(f, f"bank_statement_rows/{rows[0]['id']}/suggestions")] == [rule["id"]]
    assert get(f, f"bank_statement_rows/{rows[1]['id']}/suggestions") == []
    path = f"bank_statement_rows/{rows[0]['id']}"
    applied = request(f, path + "/apply", {"rule_id": rule["id"]}, expected=200, version=rows[0]["version"])
    assert (
        applied["document_status"] == "draft" and not Posting.objects.filter(business=f["business"]).exists()
    )
    replay = request(f, path + "/apply", {"rule_id": rule["id"]}, expected=200, version=rows[0]["version"])
    assert replay["document_id"] == applied["document_id"]
    doc = Receipt.objects.get(pk=applied["document_id"])
    assert doc.total == 100 and sorted(doc.lines.values_list("amount", flat=True)) == [30, 70]
    with pytest.raises(IntegrityError), transaction.atomic():
        Receipt.objects.filter(pk=doc.pk).update(total=99)
    discarded = request(
        f, path + "/discard", {"document_version": doc.version}, expected=200, version=applied["version"]
    )
    assert discarded["document_id"] is None and not Receipt.objects.filter(pk=doc.pk).exists()
    applied = request(f, path + "/apply", {"rule_id": rule["id"]}, expected=200, version=discarded["version"])
    posted = request(
        f, f"receipts/{applied['document_id']}/post", {}, expected=200, version=applied["document_version"]
    )
    assert posted["status"] == "posted" and get(f, "ledger/trial_balance")["balanced"]
    assert request(
        f,
        path + "/discard",
        {"document_version": posted["version"]},
        expected=400,
        version=applied["version"],
    )


def test_native_manager_bank_rules_and_source_allocations():
    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_bank_rules")
    actor = User.objects.create_superuser("bank_rule_etl", password="test-only-bank-rules-password")
    target = UUID("1d2e5ed9-946c-45fd-ad52-4db7ee39c392")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    bank = BankAccount.objects.get(business=run.business, code="BANCO")
    for direction, description, value, expected in [
        ("receipt", "ABONO SERVICIO", "100", [30, 70]),
        ("payment", "COMISION BANCO", "-15", [15]),
    ]:
        rule = BankRule.objects.get(business=run.business, direction=direction)
        row = BankStatementRow(
            business=run.business,
            bank_account=bank,
            document_date=date(2026, 12, 19),
            description=description,
            amount=Decimal(value),
            external_id="native",
        )
        assert matches(rule, row)
        lines, advance = allocate(rule, row)
        assert advance == 0 and sorted(line["amount"] for line in lines) == expected
    assert load_snapshot(snapshot, target, actor).pk == run.pk
