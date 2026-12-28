from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from django.db import IntegrityError, transaction
from test_documents import get, request, url
from test_documents import trade as trade_fixture  # noqa: F401
from test_finance import finance  # noqa: F401
from test_stock import stock  # noqa: F401
from test_valuation import invoice, valued  # noqa: F401

from apps.inventory_items.models import StockCostAllocation, StockCostLayer, StockMovement
from apps.ledger.models import Posting
from apps.legacy_import.dataset import MigrationError, read_snapshot
from apps.legacy_import.models import ImportRun
from apps.legacy_import.reconciliation import reconcile
from apps.legacy_import.services import load_snapshot
from apps.production_orders.models import ProductionOrder, ProductionOrderLine
from apps.users.models import User

pytestmark = pytest.mark.django_db(transaction=True)


def test_production_cost_physical_stock_rollback_and_reversal(valued):  # noqa: F811
    f = valued
    raw = f["product"]
    raw = request(f, f"inventory_items/{raw['id']}", {"valuation_method": "first_in_first_out"}, method="patch", version=raw["version"], expected=200)
    invoice(f, "P1", "10", "10", physical_location_id=f["warehouse"]["id"])
    finished = request(f, "inventory_items", {"item_code": "PT-1", "name": "Terminado", "inventory_account_id": raw["inventory_account_id"], "cost_account_id": f["cost"]["id"], "sales_account_id": f["revenue"]["id"]})
    data = {"reference": "PR-1", "document_date": "2026-12-19", "location_id": f["warehouse"]["id"], "lines": [
        {"kind": "finished", "inventory_item_id": finished["id"], "quantity": "3"},
        {"kind": "material", "inventory_item_id": raw["id"], "quantity": "6"},
        {"kind": "overhead", "account_id": f["cost"]["id"], "amount_base": "15"},
    ]}
    invalid = request(f, "production_orders", {**data, "reference": "PR-LACK", "lines": [{**data["lines"][0], "quantity": "3"}, {**data["lines"][1], "quantity": "11"}]})
    request(f, "production_orders/" + invalid["id"] + "/post", {}, version=invalid["version"], expected=400)
    assert Posting.objects.filter(business=f["business"]).count() == 1
    doc = request(f, "production_orders", data)
    doc = request(f, "production_orders/" + doc["id"] + "/post", {}, version=doc["version"], expected=200)
    assert Decimal(doc["total_base"]) == 75
    assert {line["kind"]: Decimal(line["cost_base"]) for line in doc["lines"]} == {"finished": 75, "material": 60, "overhead": 15}
    assert StockCostAllocation.objects.filter(outgoing_layer__production_line__document_id=doc["id"]).count() == 1
    for item, qty, value in ((raw, 4, 40), (finished, 3, 75)):
        layer = StockCostLayer.objects.filter(inventory_item_id=item["id"]).latest("ordinal")
        assert (layer.balance_quantity, layer.balance_value_base) == (qty, value)
        assert sum(StockMovement.objects.filter(inventory_item_id=item["id"]).values_list("quantity", flat=True)) == qty
    assert get(f, "ledger/trial_balance")["balanced"]
    assert get(f, "inventory_items/" + finished["id"] + "/cost_movements")["results"][0]["resource"] == "production_orders"
    assert f["client"].get(url(f, "search"), {"reference": "PR-1"}).json()["results"][0]["resource"] == "production_orders"
    with pytest.raises(IntegrityError), transaction.atomic():
        ProductionOrderLine.objects.filter(document_id=doc["id"], kind="material").update(quantity=99)
    reversed_doc = request(f, "production_orders/" + doc["id"] + "/reverse", {"effective_date": "2026-12-20", "reason": "Corrección"}, version=doc["version"], expected=200)
    assert reversed_doc["status"] == "reversed"
    assert StockCostLayer.objects.filter(inventory_item_id=finished["id"]).latest("ordinal").balance_quantity == 0
    assert StockCostLayer.objects.filter(inventory_item_id=raw["id"]).latest("ordinal").balance_value_base == 100
    assert get(f, "ledger/trial_balance")["balanced"]


def test_native_production_reconciles_materials_and_finished_items():
    snapshot = read_snapshot(Path(__file__).parent / "fixtures/legacy_production")
    actor = User.objects.create_superuser("production_etl", password="test-only-production-password")
    target = UUID("0dbe5524-a4f3-4c0a-8b26-883383dcfff1")
    try:
        run = load_snapshot(snapshot, target, actor)
    except MigrationError as exc:
        pytest.fail(f"{exc}: {ImportRun.objects.get(business_id=target).reconciliation}")
    order = ProductionOrder.objects.get(business=run.business)
    assert order.reference == "FAB-1" and order.total_base == 75
    balances = {row.inventory_item.item_code: (row.balance_quantity, row.balance_value_base) for row in StockCostLayer.objects.filter(business=run.business).order_by("ordinal")}
    assert balances == {"MP-01": (4, 40), "PT-01": (3, 75)}
    report = reconcile(run, date(2026, 12, 19))
    assert report["matches"] and report["official_inventory_verified"], report["differences"]
    assert load_snapshot(snapshot, target, actor).pk == run.pk
