from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from test_documents import get, request, trade  # noqa: F401
from test_finance import finance  # noqa: F401

from apps.specialized.models import DimensionAllocation, ExpectedPostingLine

pytestmark = pytest.mark.django_db(transaction=True)


def test_assets_acquisition_depreciation_amortization_disposal(trade):  # noqa: F811
    f = trade
    group = get(f, "ledger/account_groups")["results"]
    asset_group = next(row["id"] for row in group if row["kind"] == "asset")
    expense_group = next(row["id"] for row in group if row["kind"] == "expense")

    def account(code, group):
        return request(f, "ledger/accounts", {"code": code, "name": code, "group_id": group})["id"]

    fixed = request(
        f,
        "fixed_assets",
        {
            "item_code": "M-1",
            "name": "Máquina",
            "cost_account_id": account("FA", asset_group),
            "accumulated_account_id": account("FAD", asset_group),
            "expense_account_id": account("DE", expense_group),
            "disposal_account_id": account("DL", expense_group),
            "annual_rate": "20",
            "residual_base": "100",
        },
    )
    intangible = request(
        f,
        "intangible_assets",
        {
            "item_code": "I-1",
            "name": "Licencia",
            "cost_account_id": account("IA", asset_group),
            "accumulated_account_id": account("IAA", asset_group),
            "expense_account_id": account("AM", expense_group),
            "disposal_account_id": account("IL", expense_group),
            "annual_rate": "25",
            "method": "straight_line",
        },
    )

    def post(resource, doc):
        return request(f, resource + "/" + doc["id"] + "/post", {}, version=doc["version"], expected=200)

    acquisition = post(
        "fixed_assets/acquisitions",
        request(
            f,
            "fixed_assets/acquisitions",
            {
                "asset_id": fixed["id"],
                "document_date": "2026-12-19",
                "offset_account_id": f["capital"]["id"],
                "amount_base": "1000",
            },
        ),
    )
    post(
        "intangible_assets/acquisitions",
        request(
            f,
            "intangible_assets/acquisitions",
            {
                "asset_id": intangible["id"],
                "document_date": "2026-12-19",
                "offset_account_id": f["capital"]["id"],
                "amount_base": "600",
            },
        ),
    )
    assert Decimal(get(f, "fixed_assets/" + fixed["id"])["carrying_base"]) == 1000
    dep = post(
        "depreciation_entries",
        request(
            f,
            "depreciation_entries",
            {"document_date": "2026-12-20", "lines": [{"asset_id": fixed["id"], "amount_base": "200"}]},
        ),
    )
    amo = post(
        "amortization_entries",
        request(
            f,
            "amortization_entries",
            {"document_date": "2026-12-20", "lines": [{"asset_id": intangible["id"], "amount_base": "100"}]},
        ),
    )
    assert (
        Decimal(get(f, "fixed_assets/" + fixed["id"])["carrying_base"]) == 800
        and Decimal(get(f, "intangible_assets/" + intangible["id"])["carrying_base"]) == 500
    )
    excessive = request(
        f,
        "depreciation_entries",
        {"document_date": "2026-12-20", "lines": [{"asset_id": fixed["id"], "amount_base": "800"}]},
    )
    request(
        f, "depreciation_entries/" + excessive["id"] + "/post", {}, version=excessive["version"], expected=400
    )
    request(
        f,
        "fixed_assets/acquisitions/" + acquisition["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Orden inválida"},
        version=acquisition["version"],
        expected=400,
    )
    disposal = post(
        "fixed_assets/disposals",
        request(
            f,
            "fixed_assets/disposals",
            {
                "asset_id": fixed["id"],
                "document_date": "2026-12-21",
                "proceeds_account_id": f["cash"]["id"],
                "proceeds_base": "750",
            },
        ),
    )
    assert Decimal(disposal["cost_base"]) == 1000 and Decimal(disposal["accumulated_base"]) == 200
    assert (
        Decimal(get(f, "fixed_assets/" + fixed["id"])["carrying_base"]) == 0
        and get(f, "ledger/trial_balance")["balanced"]
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        ExpectedPostingLine.objects.filter(operation__document_id=disposal["id"]).update(debit=Decimal(1))
    request(
        f,
        "fixed_assets/disposals/" + disposal["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Corregir baja"},
        version=disposal["version"],
        expected=200,
    )
    assert Decimal(get(f, "fixed_assets/" + fixed["id"])["carrying_base"]) == 800
    request(
        f,
        "depreciation_entries/" + dep["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Corregir depreciación"},
        version=dep["version"],
        expected=200,
    )
    request(
        f,
        "amortization_entries/" + amo["id"] + "/reverse",
        {"effective_date": "2026-12-21", "reason": "Corregir amortización"},
        version=amo["version"],
        expected=200,
    )
    assert (
        Decimal(get(f, "fixed_assets/" + fixed["id"])["carrying_base"]) == 1000
        and Decimal(get(f, "intangible_assets/" + intangible["id"])["carrying_base"]) == 600
    )
    assert DimensionAllocation.objects.filter(
        business=f["business"], posting_line__posting__reversal_of__isnull=False
    ).exists()
    assert get(f, "ledger/trial_balance")["balanced"]


def test_manager_asset_register_and_financial_statements():
    from pathlib import Path
    from uuid import UUID

    from apps.fixed_assets.models import FixedAsset
    from apps.intangible_assets.models import IntangibleAsset
    from apps.legacy_import.dataset import read_snapshot
    from apps.legacy_import.services import load_snapshot
    from apps.specialized.asset_services import balances
    from apps.users.models import User

    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_assets")
    actor = User.objects.create_superuser("asset_etl", password="test-only-asset-etl-password")
    target = UUID("1d2e5ed9-946c-45fd-ad52-4db7ee39c396")
    run = load_snapshot(snapshot, target, actor)
    assert run.status == "reconciled", list(run.issues.values("code", "detail"))
    assert run.reconciliation["periods"][0]["official_assets_verified"]
    fixed = FixedAsset.objects.get(business=run.business, item_code="M-01")
    intangible = IntangibleAsset.objects.get(business=run.business, item_code="I-01")
    assert balances(fixed) == {
        "cost_base": Decimal(1000),
        "accumulated_base": Decimal(200),
        "carrying_base": Decimal(800),
    }
    assert balances(intangible) == {
        "cost_base": Decimal(600),
        "accumulated_base": Decimal(100),
        "carrying_base": Decimal(500),
    }
    assert load_snapshot(snapshot, target, actor).pk == run.pk


def test_native_opening_assets_and_disposals_reconcile():
    from datetime import date
    from pathlib import Path
    from uuid import UUID

    from apps.fixed_assets.models import AssetDisposal, FixedAsset
    from apps.intangible_assets.models import IntangibleAsset, IntangibleDisposal
    from apps.legacy_import.dataset import MigrationError, read_snapshot
    from apps.legacy_import.models import ImportRun
    from apps.legacy_import.reconciliation import reconcile
    from apps.legacy_import.services import load_snapshot
    from apps.specialized.asset_services import balances
    from apps.users.models import User

    source = read_snapshot(Path(__file__).parent / "fixtures/legacy_asset_disposal")
    actor = User.objects.create_superuser("asset_disposal_etl", password="test-only-disposal-password")
    key = UUID("1d2e5ed9-946c-45fd-ad52-4db7ee39c405")
    try:
        run = load_snapshot(source, key, actor)
    except MigrationError as exc:
        pytest.fail(f"{exc}: {ImportRun.objects.get(business_id=key).reconciliation}")
    fixed = FixedAsset.objects.get(business=run.business)
    intangible = IntangibleAsset.objects.get(business=run.business)
    assert balances(fixed, date(2026, 12, 19))["carrying_base"] == 800
    assert balances(intangible, date(2026, 12, 19))["carrying_base"] == 500
    assert balances(fixed)["carrying_base"] == balances(intangible)["carrying_base"] == 0
    assert not fixed.is_active and not intangible.is_active
    assert AssetDisposal.objects.get(business=run.business).total_base == 1000
    assert IntangibleDisposal.objects.get(business=run.business).total_base == 600
    report = reconcile(run, date(2026,12,21))
    assert report["matches"] and report["official_assets_verified"], report["differences"]
    assert load_snapshot(source,key,actor).pk == run.pk
