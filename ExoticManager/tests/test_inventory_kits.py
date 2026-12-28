from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from django.db import IntegrityError, transaction
from test_documents import commercial, get, request, url
from test_documents import trade as trade_fixture  # noqa: F401
from test_finance import finance  # noqa: F401
from test_stock import stock  # noqa: F401
from test_valuation import invoice, valued  # noqa: F401

from apps.inventory_items.models import StockCostLayer, StockMovement
from apps.inventory_kits.models import InventoryKit, InventoryKitComponent
from apps.legacy_import.dataset import read_snapshot
from apps.legacy_import.reconciliation import reconcile
from apps.legacy_import.services import load_snapshot
from apps.users.models import User

pytestmark = pytest.mark.django_db(transaction=True)


def test_kit_sale_uses_component_stock_and_exact_search(valued):  # noqa: F811
    f = valued
    invoice(f, "P1", "10", "10", physical_location_id=f["warehouse"]["id"])
    kit = request(f, "inventory_kits", {"name": "Paquete", "item_code": "KIT-01", "sales_account_id": f["revenue"]["id"], "sales_price": "65", "tax_code_id": f["tax_code"]["id"]})
    component = request(f, "inventory_kits/components", {"kit_id": kit["id"], "inventory_item_id": f["product"]["id"], "quantity": "2"})
    assert component["inventory_item_name"]
    request(f, "inventory_kits/components", {"kit_id": kit["id"], "inventory_item_id": f["product"]["id"], "quantity": "2"}, expected=400)
    with pytest.raises(IntegrityError), transaction.atomic():
        InventoryKitComponent.objects.create(business=f["other"], kit_id=kit["id"], inventory_item_id=f["product"]["id"], quantity=1)
    expanded = request(f, "inventory_kits/" + kit["id"] + "/expand", {"quantity": "3"}, expected=200)["lines"]
    assert len(expanded) == 2 and Decimal(expanded[1]["quantity"]) == 6
    query = f["client"].get(url(f, "search"), {"item_code": "KIT-01"}).json()
    assert query["results"][0]["resource"] == "inventory_kits"
    assert f["client"].get(url(f, "search"), {"item_code": "KIT-0"}).json()["count"] == 0
    doc = request(f, "sales_invoices", commercial(f, sale=True, lines=expanded, physical_location_id=f["warehouse"]["id"]))
    doc = request(f, "sales_invoices/" + doc["id"] + "/post", {}, version=doc["version"], expected=200)
    assert Decimal(doc["subtotal"]) == 195 and Decimal(doc["tax_total"]) == Decimal("37.05")
    balance = StockCostLayer.objects.filter(inventory_item_id=f["product"]["id"]).order_by("ordinal").last()
    assert balance.balance_quantity == 4 and balance.balance_value_base == 40
    assert sum(StockMovement.objects.filter(inventory_item_id=f["product"]["id"]).values_list("quantity", flat=True)) == 4
    assert get(f, "ledger/trial_balance")["balanced"]


def test_native_kit_import_reconciles_components_and_replays():
    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_inventory_kit")
    actor = User.objects.create_superuser("kit_etl", password="test-only-kit-password")
    target = UUID("b40961ed-b6f9-45ae-95de-2af80207014d")
    from apps.legacy_import.dataset import MigrationError
    from apps.legacy_import.models import ImportRun
    try:
        run = load_snapshot(snapshot, target, actor)
    except MigrationError as exc:
        pytest.fail(f"{exc}: {ImportRun.objects.get(business_id=target).reconciliation}")
    assert run.status == "reconciled", run.reconciliation
    kit = InventoryKit.objects.get(business=run.business)
    assert kit.item_code == "KIT-001" and kit.components.count() == 2
    balances = {row.inventory_item.item_code: (row.balance_quantity, row.balance_value_base) for row in StockCostLayer.objects.filter(business=run.business).order_by("ordinal")}
    assert balances == {"KIT-A": (4, 40), "KIT-B": (7, 105)}
    report = reconcile(run, date(2026, 12, 19))
    assert report["matches"] and report["official_inventory_verified"], report["differences"]
    assert load_snapshot(snapshot, target, actor).pk == run.pk
