from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest
from django.db import IntegrityError, close_old_connections, transaction
from rest_framework.test import APIClient
from test_documents import (
    commercial,
    get,
    request,
)
from test_documents import trade as trade_fixture  # noqa: F401
from test_finance import finance  # noqa: F401

from apps.goods_receipts.models import GoodsReceipt
from apps.inventory_items.models import StockMovement
from apps.ledger.models import Posting

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def stock(trade_fixture):  # noqa: F811
    f = trade_fixture
    f["warehouse"] = f["request"]("inventory_locations", {"code": "A", "name": "Principal"})
    f["destination"] = f["request"]("inventory_locations", {"code": "B", "name": "Secundario"})
    account = f["request"]("ledger/accounts", {"code": "1435", "name": "Inventario",
                                              "group_id": f["asset"]["id"], "role": "inventory"})
    f["product"] = f["request"]("inventory_items", {"item_code": "SKU-1", "name": "Producto",
                                                     "inventory_account_id": account["id"],
                                                     "sales_account_id": f["revenue"]["id"]})
    return f


def draft(f, resource, reference, qty, **extra):
    data = {
        "reference": reference, "document_date": "2026-12-19", "location_id": f["warehouse"]["id"],
        "lines": [{"inventory_item_id": f["product"]["id"], "quantity": qty}],
    }
    if resource == "inventory_transfers":
        data["destination_id"] = f["destination"]["id"]
    else:
        data["party_id"] = f["customer" if resource == "delivery_notes" else "supplier"]["id"]
    return request(f, resource, data | extra)


def confirm(f, resource, doc, expected=200, **kwargs):
    return request(f, f"{resource}/{doc['id']}/confirm", {}, version=doc["version"], expected=expected, **kwargs)


def reverse(f, resource, doc, day="2026-12-20", expected=200):
    return request(f, f"{resource}/{doc['id']}/reverse", {"effective_date": day},
                   version=doc["version"], expected=expected)


def balance(f, location, day="2026-12-21"):
    response = f["client"].get(f"/api/v1/businesses/{f['business'].pk}/inventory_locations/{location['id']}/stock/",
                               {"as_of": day, "item_code": "SKU-1"})
    assert response.status_code == 200, response.content
    return sum((Decimal(row["quantity"]) for row in response.json()["results"]), Decimal(0))


def order(f, sale=False, qty="10"):
    resource = "sales_orders" if sale else "purchase_orders"
    data = commercial(f, sale=sale)
    data["lines"] = [{"inventory_item_id": f["product"]["id"], "quantity": qty, "unit_price": "100"}]
    doc = request(f, resource, data)
    return request(f, f"{resource}/{doc['id']}/issue", {}, expected=200, version=doc["version"])


def test_physical_inventory_and_order_fulfillment(stock):
    f = stock
    purchase = order(f)
    sale = order(f, sale=True, qty="5")
    receipt = draft(f, "goods_receipts", "GR-1", "8", order_id=purchase["id"],
                    lines=[{"inventory_item_id": f["product"]["id"], "quantity": "8",
                            "order_line_id": purchase["lines"][0]["id"]}])
    assert balance(f, f["warehouse"]) == 0
    receipt = confirm(f, "goods_receipts", receipt)
    purchase = get(f, f"purchase_orders/{purchase['id']}")
    assert Decimal(purchase["lines"][0]["fulfilled_quantity"]) == 8
    assert Decimal(purchase["lines"][0]["pending_fulfillment_quantity"]) == 2
    assert Decimal(purchase["lines"][0]["remaining_quantity"]) == 10
    request(f, f"purchase_orders/{purchase['id']}/cancel", {}, expected=400, version=purchase["version"])
    overflow = draft(f, "goods_receipts", "GR-2", "3", order_id=purchase["id"],
                     lines=[{"inventory_item_id": f["product"]["id"], "quantity": "3",
                             "order_line_id": purchase["lines"][0]["id"]}])
    confirm(f, "goods_receipts", overflow, 400)
    transfer = confirm(f, "inventory_transfers", draft(f, "inventory_transfers", "TR-1", "3"))
    delivery = draft(f, "delivery_notes", "DN-1", "5", order_id=sale["id"],
                     lines=[{"inventory_item_id": f["product"]["id"], "quantity": "5",
                             "order_line_id": sale["lines"][0]["id"]}])
    delivery = confirm(f, "delivery_notes", delivery)
    assert balance(f, f["warehouse"]) == 0
    assert balance(f, f["destination"]) == 3
    assert Decimal(get(f, f"sales_orders/{sale['id']}")["lines"][0]["fulfilled_quantity"]) == 5
    reverse(f, "goods_receipts", receipt, expected=400)
    reverse(f, "delivery_notes", delivery)
    reverse(f, "inventory_transfers", transfer)
    reverse(f, "goods_receipts", receipt)
    assert balance(f, f["warehouse"]) == balance(f, f["destination"]) == 0
    assert balance(f, f["destination"], "2026-12-19") == 3
    assert Decimal(get(f, f"purchase_orders/{purchase['id']}")["lines"][0]["fulfilled_quantity"]) == 0
    assert StockMovement.objects.filter(business=f["business"]).count() == 8
    assert Posting.objects.filter(business=f["business"]).count() == 0


def test_stock_database_guards_and_concurrent_delivery(stock):
    f = stock
    receipt = draft(f, "goods_receipts", "GR", "5")
    with pytest.raises(IntegrityError), transaction.atomic():
        GoodsReceipt.objects.filter(pk=receipt["id"]).update(status="posted", version=2)
    receipt = confirm(f, "goods_receipts", receipt)
    move = StockMovement.objects.get(business=f["business"])
    with pytest.raises(IntegrityError), transaction.atomic():
        StockMovement.objects.filter(pk=move.pk).update(quantity=99)
    with pytest.raises(IntegrityError), transaction.atomic():
        StockMovement.objects.filter(pk=move.pk).delete()
    deliveries = [draft(f, "delivery_notes", ref, "4") for ref in ("D-1", "D-2")]
    barrier = Barrier(2)

    def send(doc):
        close_old_connections()
        try:
            client = APIClient()
            client.force_login(f["user"])
            barrier.wait(timeout=10)
            response = client.post(f"/api/v1/businesses/{f['business'].pk}/delivery_notes/{doc['id']}/confirm/",
                                   {}, format="json", HTTP_IF_MATCH=f'"{doc["version"]}"')
            return response.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(send, deliveries)) == [200, 400]
    assert balance(f, f["warehouse"]) == 1
    assert StockMovement.objects.filter(business=f["business"]).count() == 2


def test_stock_history_exact_search_invoice_separation_and_backdating(stock):
    f = stock
    receipt = confirm(f, "goods_receipts", draft(f, "goods_receipts", "RECEIPT-1", "5.25"))
    too_early = draft(f, "delivery_notes", "EARLY", "1", document_date="2026-12-18")
    confirm(f, "delivery_notes", too_early, 400)
    purchase = commercial(f, sale=False, reference="FINANCIAL", quantity="5.25")
    purchase["lines"] = [{"inventory_item_id": f["product"]["id"], "quantity": "5.25", "unit_price": "100"}]
    invoice = request(f, "purchase_invoices", purchase)
    request(f, f"purchase_invoices/{invoice['id']}/post", {}, version=invoice["version"], expected=200)
    assert balance(f, f["warehouse"]) == Decimal("5.25")
    posting = Posting.objects.get(business=f["business"])
    assert posting.is_finalized
    assert sum(line.debit_base for line in posting.lines.all()) == sum(line.credit_base for line in posting.lines.all())
    confirm(f, "goods_receipts", receipt, 400)
    response = f["client"].get(f"/api/v1/businesses/{f['business'].pk}/inventory_locations/{f['warehouse']['id']}/movements/",
                               {"item_code": "SKU-1"})
    assert response.status_code == 200, response.content
    rows = response.json()["results"]
    assert len(rows) == 1 and rows[0]["reference"] == "RECEIPT-1" and rows[0]["document_id"] == receipt["id"]
    assert not rows[0]["is_reversal"]
    assert f["client"].get(f"/api/v1/businesses/{f['business'].pk}/inventory_locations/{f['warehouse']['id']}/stock/",
                           {"item_code": "sku-1"}).json()["count"] == 0
    reverse(f, "goods_receipts", receipt)
    assert balance(f, f["warehouse"]) == 0
    assert Posting.objects.filter(business=f["business"]).count() == 1


def test_warehouse_only_listener_receives_stock_refresh(stock, monkeypatch):
    from unittest.mock import AsyncMock

    f = stock
    layer = type("Layer", (), {})()
    layer.group_send = AsyncMock()
    monkeypatch.setattr("apps.integrations.events.get_channel_layer", lambda: layer)
    doc = draft(f, "goods_receipts", "NOTIFY", "1")
    assert all(not call.args[0].endswith(".inventory_locations") for call in layer.group_send.call_args_list)
    layer.group_send.reset_mock()
    confirm(f, "goods_receipts", doc)
    messages = [call.args[1]["message"] for call in layer.group_send.call_args_list
                if call.args[0].endswith(".inventory_locations")]
    assert len(messages) == 1
    assert messages[0]["event_type"] == "stock_changed"
    assert set(messages[0]) == {"event_id", "event_type", "resource"}


def test_stock_unauthorized_company_cannot_probe_related_records(stock):
    from apps.inventory_locations.models import InventoryLocation

    f = stock
    location = InventoryLocation.objects.create(business=f["other"], code="OTHER", name="Ajeno")
    resource = f"/api/v1/businesses/{f['other'].pk}/goods_receipts/"
    for key in (str(location.pk), f["warehouse"]["id"]):
        response = f["client"].post(resource, {"location_id": key}, format="json")
        assert response.status_code == 404
    response = f["client"].post(f"/api/v1/businesses/{f['business'].pk}/goods_receipts/", {
        "reference": "CROSS-TENANT", "document_date": "2026-12-19", "location_id": str(location.pk),
        "party_id": f["supplier"]["id"], "lines": [{"inventory_item_id": f["product"]["id"], "quantity": "1"}],
    }, format="json")
    assert response.status_code == 400
