from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from test_documents import get, request
from test_documents import trade as trade_fixture  # noqa: F401
from test_finance import finance  # noqa: F401
from test_stock import stock  # noqa: F401
from test_valuation import valued  # noqa: F401

from apps.inventory_items.models import StockCostLayer, StockMovement
from apps.legacy_import.dataset import MigrationError, read_snapshot
from apps.legacy_import.models import ImportRun
from apps.legacy_import.reconciliation import reconcile
from apps.legacy_import.services import load_snapshot
from apps.opening_balances.models import OpeningBalanceImport, OpeningInventoryItem
from apps.users.models import User

pytestmark = pytest.mark.django_db(transaction=True)


def test_opening_inventory_ledger_and_locations_reversal(valued):  # noqa: F811
    f = valued
    item=f["product"]
    payload={"effective_date":"2026-12-19","description":"Apertura física", "lines":[
        {"account_id":item["inventory_account_id"],"currency_id":str(f["base"].pk),"debit":"120","credit":"0"},
        {"account_id":f["capital"]["id"],"currency_id":str(f["base"].pk),"debit":"0","credit":"120"}],
        "inventory":[{"inventory_item_id":item["id"],"value_base":"120","locations":[{"location_id":f["warehouse"]["id"],"quantity":"8"},{"location_id":f["destination"]["id"],"quantity":"2"}],
                       "commitments":[{"supplier_id":f["supplier"]["id"],"quantity":"3"},{"customer_id":f["customer"]["id"],"quantity":"1"}]}]}
    request(f,"opening_balances",{**payload,"lines":[{**payload["lines"][0],"debit":"119"},{**payload["lines"][1],"credit":"119"}]},expected=400)
    assert not OpeningBalanceImport.objects.filter(business=f["business"]).exists()
    opening=request(f,"opening_balances",payload)
    assert Decimal(opening["inventory"][0]["owned_quantity"])==12
    assert StockCostLayer.objects.get(business=f["business"]).balance_value_base==120
    assert sum(StockMovement.objects.filter(business=f["business"]).values_list("quantity",flat=True))==10
    assert get(f,"ledger/trial_balance")["balanced"]
    result=request(f,"opening_balances/"+opening["id"]+"/reverse",{"effective_date":"2026-12-20","reason":"Corrección"},version=opening["version"],expected=200)
    assert result["stock_reversal_date"]=="2026-12-20"
    assert StockCostLayer.objects.filter(business=f["business"]).latest("ordinal").balance_quantity==0
    assert sum(StockMovement.objects.filter(business=f["business"]).values_list("quantity",flat=True))==0


def test_zero_book_value_opening_inventory(valued):  # noqa: F811
    f=valued
    opening=request(f,"opening_balances",{"effective_date":"2026-12-19","lines":[],"inventory":[{"inventory_item_id":f["product"]["id"],"value_base":"0","locations":[{"location_id":f["warehouse"]["id"],"quantity":"2"}]}]})
    assert opening["posting_id"] is None and opening["stock_finalized"]
    assert StockCostLayer.objects.get(business=f["business"]).balance_quantity==2
    request(f,"opening_balances/"+opening["id"]+"/reverse",{"effective_date":"2026-12-20","reason":"Corrección"},version=opening["version"],expected=200)
    assert StockCostLayer.objects.filter(business=f["business"]).latest("ordinal").balance_quantity==0


def test_native_opening_inventory_reconciles_and_replays():
    snapshot=read_snapshot(Path(__file__).parent/"fixtures/legacy_inventory_opening")
    actor=User.objects.create_superuser("inventory_opening_etl",password="test-only-opening")
    target=UUID("e4b65405-dea6-4fcc-9644-cfb0ce7388dd")
    try:
        run=load_snapshot(snapshot,target,actor)
    except MigrationError as exc:
        pytest.fail(f"{exc}: {ImportRun.objects.get(business_id=target).reconciliation}")
    opening=OpeningInventoryItem.objects.get(business=run.business)
    assert opening.owned_quantity==12 and opening.value_base==120 and opening.commitments.count()==2
    last=StockCostLayer.objects.filter(business=run.business).latest("ordinal")
    assert last.balance_quantity==10 and last.balance_value_base==100
    report=reconcile(run,date(2026,12,19))
    assert report["matches"] and report["official_inventory_verified"],report["differences"]
    assert load_snapshot(snapshot,target,actor).pk==run.pk
