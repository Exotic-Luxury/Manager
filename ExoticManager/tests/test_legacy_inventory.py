from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid5

import pytest
from django.db.models import Sum

from apps.inventory_items.models import (
    InventoryItem,
    InventoryUnitCost,
    StockCostAllocation,
    StockCostLayer,
    StockMovement,
)
from apps.ledger.models import Posting
from apps.legacy_import.dataset import read_snapshot
from apps.legacy_import.reconciliation import reconcile
from apps.legacy_import.services import load_snapshot
from apps.users.models import User

pytestmark = pytest.mark.django_db(transaction=True)
FIXTURES = Path(__file__).parent / "fixtures"
TARGET = UUID("7a1ce4e3-4498-4980-91ed-4d1527102fd1")


@pytest.mark.parametrize(("method", "valuation_method", "value", "allocations"), [
    ("fifo", "first_in_first_out", Decimal(90), 2),
    ("combined", "first_in_first_out", Decimal(90), 2),
    ("returns", "first_in_first_out", Decimal(70), 3),
    ("manual", "manual", Decimal(80), 0),
    ("average", "weighted_average_cost", Decimal(70), 0),
])
def test_original_manager_inventory_import_and_replay(method, valuation_method, value, allocations):
    snapshot = read_snapshot(FIXTURES / f"legacy_inventory_{method}")
    target_id = uuid5(TARGET, method)
    actor = User.objects.create_superuser("inventory_etl", password="test-only-operator-password")
    run = load_snapshot(snapshot, target_id, actor)
    assert run.status == "reconciled", list(run.issues.values_list("code", "detail"))
    run.business.refresh_from_db()
    assert run.business.migration_status == "ready"
    assert not run.object_maps.exclude(status__in=["loaded", "archived"]).exists()
    item = InventoryItem.objects.get(business=run.business, item_code="SKU-VAL")
    assert item.valuation_method == valuation_method
    assert InventoryUnitCost.objects.get(inventory_item=item).legacy_reference_only == (method != "manual")
    last = StockCostLayer.objects.filter(inventory_item=item).order_by("ordinal").last()
    assert last.balance_quantity == Decimal(5) and last.balance_value_base == value
    assert StockCostAllocation.objects.filter(business=run.business).count() == allocations
    assert StockMovement.objects.filter(business=run.business).aggregate(total=Sum("quantity"))["total"] == 5
    report = reconcile(run, date(2026, 12, 19))
    assert report["matches"], report["differences"]
    physical = StockMovement.objects.filter(business=run.business).values("location__code").annotate(quantity=Sum("quantity"))
    assert {row["location__code"]: row["quantity"] for row in physical} == {"A": 3, "B": 2}
    assert report["official_inventory_verified"]
    if method in ("combined", "returns"):
        from apps.delivery_notes.models import DeliveryNote
        from apps.goods_receipts.models import GoodsReceipt

        assert GoodsReceipt.objects.filter(business=run.business, invoice__isnull=False).count() == 2
        assert DeliveryNote.objects.filter(business=run.business, invoice__isnull=False).count() == 1
    postings = Posting.objects.filter(business=run.business).count()
    assert postings == (8 if method == "returns" else 5)
    assert load_snapshot(snapshot, target_id, actor).pk == run.pk
    assert Posting.objects.filter(business=run.business).count() == postings
    # Independent official value evidence must reject even a one-cent discrepancy.
    original_value = run.manifest["official_inventory"][0]["values"][0]["value_base"]
    run.manifest["official_inventory"][0]["values"][0]["value_base"] = str(value + Decimal("0.01"))
    mismatch = reconcile(run, date(2026,12,19))
    assert not mismatch["matches"]
    assert any(issue["code"] == "manager_inventory_value_difference" for issue in mismatch["differences"])
    run.manifest["official_inventory"][0]["values"][0]["value_base"] = original_value
