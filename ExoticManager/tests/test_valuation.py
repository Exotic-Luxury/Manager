from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from test_documents import commercial, get, request
from test_documents import trade as trade_fixture  # noqa: F401
from test_finance import finance  # noqa: F401
from test_stock import (
    balance,
    confirm,
    draft,
    stock,  # noqa: F401
)
from test_stock import reverse as reverse_stock

from apps.inventory_items.models import StockCostLayer
from apps.ledger.models import Posting

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def valued(stock):  # noqa: F811
    f = stock
    f["product"] = request(f, f"inventory_items/{f['product']['id']}", {"cost_account_id": f["cost"]["id"]},
                           method="patch", version=f["product"]["version"], expected=200)
    return f


def invoice(f, ref, qty, price, *, sale=False, day="2026-12-19", expected=200, post=True, **extra):
    data = commercial(f, sale=sale, reference=ref, document_date=day,
                      lines=[{"inventory_item_id": f["product"]["id"], "quantity": qty, "unit_price": price}], **extra)
    resource = "sales_invoices" if sale else "purchase_invoices"
    doc = request(f, resource, data)
    return request(f, f"{resource}/{doc['id']}/post", {}, version=doc["version"], expected=expected) if post else doc


def reverse_invoice(f, resource, doc, expected=200, day="2026-12-20"):
    return request(f, f"{resource}/{doc['id']}/reverse", {"effective_date": day, "reason": "Corrección"},
                   version=doc["version"], expected=expected)


def last(f):
    return StockCostLayer.objects.filter(business=f["business"], inventory_item_id=f["product"]["id"]).order_by("ordinal").last()


def cost_balance(f, quantity, value):
    layer = last(f)
    assert (layer.balance_quantity, layer.balance_value_base) == (Decimal(quantity), Decimal(value))


def write_off(f, ref, qty, day="2026-12-19"):
    return request(f, "inventory_write_offs", {"reference": ref, "document_date": day,
                    "location_id": f["warehouse"]["id"], "expense_account_id": f["cost"]["id"],
                    "lines": [{"inventory_item_id": f["product"]["id"], "quantity": qty}]})


def test_moving_average_ownership_cost_writeoff_and_reverse(valued):
    f = valued
    receipt = confirm(f, "goods_receipts", draft(f, "goods_receipts", "PHYS", "10"))
    # Receipt is physical only; purchases determine ownership and carrying value.
    assert not StockCostLayer.objects.filter(business=f["business"]).exists()
    first = invoice(f, "P1", "6", "10")
    second = invoice(f, "P2", "4", "20")
    cost_balance(f, "10", "140")
    sale = invoice(f, "S1", "3", "35", sale=True)
    cost_balance(f, "7", "98")
    assert balance(f, f["warehouse"]) == 10
    cost = Posting.objects.get(source__kind="inventory_cost", source__document_id=sale["id"])
    assert sum(line.debit_base for line in cost.lines.all()) == Decimal(42)
    assert sum(line.credit_base for line in cost.lines.all()) == Decimal(42)
    delivery = confirm(f, "delivery_notes", draft(f, "delivery_notes", "DN", "3"))
    assert balance(f, f["warehouse"]) == 7
    cost_balance(f, "7", "98")
    loss = confirm(f, "inventory_write_offs", write_off(f, "BI", "2"))
    assert Decimal(loss["total_base"]) == 28
    assert Decimal(loss["lines"][0]["cost_base"]) == 28
    cost_balance(f, "5", "70")
    assert balance(f, f["warehouse"]) == 5
    reverse_invoice(f, "sales_invoices", sale, expected=400)
    reverse_invoice(f, "purchase_invoices", first, expected=400)
    assert Posting.objects.filter(business=f["business"]).count() == 5
    reverse_stock(f, "inventory_write_offs", loss)
    cost_balance(f, "7", "98")
    assert balance(f, f["warehouse"]) == 7
    reverse_invoice(f, "sales_invoices", sale)
    cost_balance(f, "10", "140")
    reverse_stock(f, "delivery_notes", delivery)
    reverse_invoice(f, "purchase_invoices", second)
    reverse_invoice(f, "purchase_invoices", first)
    cost_balance(f, "0", "0")
    reverse_stock(f, "goods_receipts", receipt)
    assert balance(f, f["warehouse"]) == 0
    assert Posting.objects.filter(business=f["business"]).count() == 10
    assert StockCostLayer.objects.filter(business=f["business"]).count() == 8
    assert get(f, "ledger/trial_balance")["balanced"]


def test_rounding_and_owned_stock_guard(valued):
    f = valued
    purchase = invoice(f, "ROUND", "3", "0.3333333333")  # subtotal rounds to 1.00
    cost_balance(f, "3", "1")
    sale = invoice(f, "OUT1", "1", "1", sale=True)
    cost_balance(f, "2", "0.67")
    invoice(f, "OVER", "3", "2", sale=True, expected=400)
    assert Posting.objects.filter(business=f["business"]).count() == 3
    invoice(f, "OUT2", "1", "1", sale=True)
    cost_balance(f, "1", "0.33")
    invoice(f, "OUT3", "1", "1", sale=True)
    cost_balance(f, "0", "0")
    invoice(f, "EARLY", "3", "1", day="2026-12-18", expected=400)
    reverse_invoice(f, "purchase_invoices", purchase, expected=400)
    reverse_invoice(f, "sales_invoices", sale, expected=400)
    assert get(f, "ledger/trial_balance")["balanced"]


def test_writeoff_requires_both_physical_and_owned_stock_and_sql_guards(valued):
    f = valued
    invoice(f, "OWN", "4", "10")
    loss = write_off(f, "LACK", "2")
    confirm(f, "inventory_write_offs", loss, expected=400)
    cost_balance(f, "4", "40")
    assert Posting.objects.filter(business=f["business"]).count() == 1
    confirm(f, "goods_receipts", draft(f, "goods_receipts", "PHYS-ONLY", "6"))
    confirm(f, "inventory_write_offs", write_off(f, "OVER", "5"), expected=400)
    assert balance(f, f["warehouse"]) == 6
    cost_balance(f, "4", "40")
    layer = last(f)
    with pytest.raises(IntegrityError), transaction.atomic():
        StockCostLayer.objects.filter(pk=layer.pk).update(value_base=999)
    with pytest.raises(IntegrityError), transaction.atomic():
        StockCostLayer.objects.filter(pk=layer.pk).delete()
    # Once a valued account is in use, direct financial postings without ownership are rejected.
    journal = request(f, "journal_entries", {"entry_date": "2026-12-19", "description": "No asignado",
                        "lines": [{"account_id": f["product"]["inventory_account_id"], "currency_id": str(f["base"].pk),
                                   "debit": "1", "credit": "0"},
                                  {"account_id": f["capital"]["id"], "currency_id": str(f["base"].pk),
                                   "debit": "0", "credit": "1"}]})
    request(f, f"journal_entries/{journal['id']}/post", {}, version=journal["version"], expected=409)
    cost_balance(f, "4", "40")


def test_currency_cost_layers_and_api_history(valued):
    f = valued
    usd = request(f, "currencies", {"currency_code": "USD"})
    request(f, "currencies/rates", {"currency_id": usd["id"], "effective_date": "2026-12-19", "rate_to_base": "3.25"})
    invoice(f, "USD-P1", "2", "10", currency_id=usd["id"])
    cost_balance(f, "2", "65")
    doc = request(f, "sales_invoices", commercial(f, sale=True, currency_id=usd["id"], reference="USD-S1",
        lines=[{"inventory_item_id": f["product"]["id"], "quantity": "0.5", "unit_price": "20"},
               {"inventory_item_id": f["product"]["id"], "quantity": "0.5", "unit_price": "20"}]))
    doc = request(f, f"sales_invoices/{doc['id']}/post", {}, version=doc["version"], expected=200)
    assert Decimal(doc["inventory_cost_base"]) == Decimal("32.50")
    cost_posting = Posting.objects.get(pk=doc["inventory_cost_posting_id"])
    assert all(line.currency_id == f["base"].pk for line in cost_posting.lines.all())
    cost_balance(f, "1", "32.50")
    result = f["client"].get(f"/api/v1/businesses/{f['business'].pk}/inventory_items/valuation/",
                              {"item_code": "SKU-1", "as_of": "2026-12-19"})
    assert result.status_code == 200, result.content
    row = result.json()["results"][0]
    assert Decimal(row["owned_quantity"]) == 1 and Decimal(row["value_base"]) == Decimal("32.50")
    assert Decimal(row["physical_quantity"]) == 0 and not row["reconciliation_required"]
    history = get(f, f"inventory_items/{f['product']['id']}/cost_movements")
    assert history["count"] == 3 and history["results"][0]["resource"] == "sales_invoices"
    reverse_invoice(f, "sales_invoices", doc)
    cost_balance(f, "2", "65")


def test_zero_valued_units_and_database_requires_cost_layers(valued, monkeypatch):
    f = valued
    data = commercial(f, reference="FREE", lines=[
        {"inventory_item_id": f["product"]["id"], "quantity": "2", "unit_price": "0"},
        {"non_inventory_item_id": f["item"]["id"], "quantity": "1", "unit_price": "1"},
    ])
    purchase = request(f, "purchase_invoices", data)
    request(f, f"purchase_invoices/{purchase['id']}/post", {}, version=purchase["version"], expected=200)
    cost_balance(f, "2", "0")
    sale = invoice(f, "FREE-SALE", "1", "1", sale=True)
    assert sale["inventory_cost_base"] is not None and Decimal(sale["inventory_cost_base"]) == 0
    assert sale["inventory_cost_posting_id"] is None
    confirm(f, "goods_receipts", draft(f, "goods_receipts", "FREE-STOCK", "1"))
    loss = confirm(f, "inventory_write_offs", write_off(f, "FREE-LOSS", "1"))
    assert loss["posting_id"] is None
    cost_balance(f, "0", "0")
    reverse_stock(f, "inventory_write_offs", loss)
    cost_balance(f, "1", "0")
    monkeypatch.setattr("apps.inventory_items.valuation.apply_invoice_valuation", lambda *args, **kwargs: None)
    invoice(f, "SQL-BYPASS", "1", "1", day="2026-12-20", expected=409)
    cost_balance(f, "1", "0")


def test_immutable_valued_policy(valued):
    f = valued
    invoice(f, "WAC", "2", "9")
    request(f, f"inventory_items/{f['product']['id']}", {"valuation_method": "manual"},
            method="patch", version=f["product"]["version"], expected=400)
    cost_balance(f, "2", "18")


def fifo_product(f):
    f['product']=request(f,f"inventory_items/{f['product']['id']}",{'valuation_method':'first_in_first_out'},method='patch',version=f['product']['version'],expected=200)


def test_fifo_lots_consumption_reversal_and_trace(valued):
    from apps.inventory_items.models import StockCostAllocation

    f=valued
    fifo_product(f)
    first=invoice(f,'FIFO-P1','6','10',day='2026-12-17')
    invoice(f,'FIFO-P2','4','20',day='2026-12-18')
    confirm(f,'goods_receipts',draft(f,'goods_receipts','FIFO-R','10'))
    sale_doc=request(f,'sales_invoices',commercial(f,sale=True,reference='FIFO-S',lines=[
        {'inventory_item_id':f['product']['id'],'quantity':'5','unit_price':'35'},
        {'inventory_item_id':f['product']['id'],'quantity':'2','unit_price':'35'},
    ]))
    sale_doc=request(f,f"sales_invoices/{sale_doc['id']}/post",{},version=sale_doc['version'],expected=200)
    assert Decimal(sale_doc['inventory_cost_base'])==80
    cost_balance(f,'3','60')
    allocations=list(StockCostAllocation.objects.filter(outgoing_layer__sales_line__document_id=sale_doc['id']).order_by('outgoing_layer__ordinal','lot_layer__ordinal').values_list('quantity','value_base'))
    assert allocations==[(Decimal(5),Decimal(50)),(Decimal(1),Decimal(10)),(Decimal(1),Decimal(20))]
    history=get(f,f"inventory_items/{f['product']['id']}/cost_movements")
    assert [row['purchase_reference'] for row in history['results'][0]['fifo_allocations']]==['FIFO-P1','FIFO-P2']
    valuation=f['client'].get(f"/api/v1/businesses/{f['business'].pk}/inventory_items/valuation/",{'item_code':'SKU-1','as_of':'2026-12-19'}).json()['results'][0]
    assert not valuation['reconciliation_required'] and Decimal(valuation['value_base'])==60
    confirm(f,'delivery_notes',draft(f,'delivery_notes','FIFO-D','7'))
    loss=confirm(f,'inventory_write_offs',write_off(f,'FIFO-B','1'))
    assert Decimal(loss['total_base'])==20
    cost_balance(f,'2','40')
    reverse_invoice(f,'purchase_invoices',first,expected=400)
    reverse_stock(f,'inventory_write_offs',loss)
    reverse_invoice(f,'sales_invoices',sale_doc)
    cost_balance(f,'10','140')
    resold=invoice(f,'FIFO-S2','4','10',sale=True,day='2026-12-20')
    assert Decimal(resold['inventory_cost_base'])==40
    cost_balance(f,'6','100')
    assert StockCostAllocation.objects.filter(business=f['business']).count()==5
    with pytest.raises(IntegrityError),transaction.atomic():
        StockCostAllocation.objects.filter(business=f['business']).update(value_base=0)
    assert get(f,'ledger/trial_balance')['balanced']
    from django.core.management import call_command
    call_command('verify_inventory_valuation',business_id=f['business'].pk)


def test_fifo_fractional_residual_and_missing_allocations(valued,monkeypatch):
    from apps.inventory_items.models import StockCostAllocation
    f=valued
    fifo_product(f)
    invoice(f,'FIFO-FRAC','3','0.3333333333')
    invoice(f,'FIFO-NEW','1','2')
    for index,expected in enumerate(('0.33','0.34','0.33'),1):
        sold=invoice(f,f'FIFO-O{index}','1','3',sale=True)
        assert Decimal(sold['inventory_cost_base'])==Decimal(expected)
    cost_balance(f,'1','2')
    monkeypatch.setattr(StockCostAllocation.objects,'bulk_create',lambda *args,**kwargs:[])
    invoice(f,'FIFO-MISSING','1','5',sale=True,expected=409)
    cost_balance(f,'1','2')
    assert get(f,'ledger/trial_balance')['balanced']


def test_manual_cost_history_and_adjustment(valued):
    from django.core.management import call_command

    from apps.inventory_items.models import InventoryUnitCost, InventoryValueAdjustment

    f = valued
    product = f['product'] = request(f, f"inventory_items/{f['product']['id']}", {'valuation_method':'manual'},
                                     method='patch', version=f['product']['version'], expected=200)
    path = 'inventory_items/' + product['id']
    invoice(f, 'MAN-P1', '6', '10', day='2026-12-17')
    invoice(f, 'MAN-P2', '4', '20', day='2026-12-18')
    invoice(f, 'NO-COST', '1', '40', sale=True, expected=400)
    cost = request(f, path+'/unit_costs', {'effective_date':'2026-12-19','unit_cost_base':'12'})
    confirm(f, 'goods_receipts', draft(f, 'goods_receipts', 'MAN-GR','10'))
    sale = invoice(f, 'MAN-S','3','35', sale=True)
    assert Decimal(sale['inventory_cost_base']) == 36
    cost_balance(f, '7','104')
    confirm(f, 'delivery_notes', draft(f,'delivery_notes','MAN-DN','3'))
    loss = confirm(f, 'inventory_write_offs', write_off(f,'MAN-LOSS','2'))
    assert Decimal(loss['total_base']) == 24
    cost_balance(f,'5','80')
    request(f, path+'/unit_costs', {'effective_date':'2026-12-18','unit_cost_base':'14'},expected=400)
    assert get(f,path+'/unit_costs')['count']==1
    history = get(f,path+'/cost_movements')
    assert Decimal(history['results'][0]['manual_unit_cost_base']) == 12
    row = f['client'].get(f"/api/v1/businesses/{f['business'].pk}/inventory_items/valuation/", {'item_code':'SKU-1','as_of':'2026-12-19'}).json()['results'][0]
    assert not row['reconciliation_required'] and Decimal(row['value_base'])==80
    invoice(f,'NEED-ADJUSTMENT','5','35',sale=True,day='2026-12-20',expected=400)
    adjustment = request(f,path+'/adjustments',{'effective_date':'2026-12-20','target_value_base':'60',
                         'expense_account_id':f['cost']['id'],'reason':'Ajuste de costo manual'})
    cost_balance(f,'5','60')
    assert Decimal(adjustment['previous_value_base'])==80 and Decimal(adjustment['target_value_base'])==60
    assert adjustment['posting_id']
    posting = Posting.objects.get(pk=adjustment['posting_id'])
    assert posting.lines.get(account_id=f['cost']['id']).debit_base==20
    history = get(f,path+'/cost_movements')
    assert history['results'][0]['adjustment_id']==adjustment['id']
    final_sale = invoice(f,'MAN-LAST','5','35',sale=True,day='2026-12-20')
    cost_balance(f,'0','0')
    reversal_path = path+'/adjustments/'+adjustment['id']+'/reverse'
    request(f,reversal_path,{'effective_date':'2026-12-21','reason':'Corrección'},expected=400)
    reverse_invoice(f,'sales_invoices',final_sale,day='2026-12-21')
    reverted = request(f,reversal_path,{'effective_date':'2026-12-21','reason':'Corrección'},expected=200)
    assert reverted['reversal_date']=='2026-12-21'
    cost_balance(f,'5','80')
    assert get(f,'ledger/trial_balance')['balanced']
    with pytest.raises(IntegrityError), transaction.atomic():
        InventoryUnitCost.objects.filter(pk=cost['id']).update(unit_cost_base=4)
    with pytest.raises(IntegrityError), transaction.atomic():
        InventoryValueAdjustment.objects.filter(pk=adjustment['id']).delete()
    call_command('verify_inventory_valuation',business_id=f['business'].pk)


def test_invoice_physical_documents_are_atomic_and_reversed_from_invoice(valued, monkeypatch):
    f = valued
    purchase = invoice(f, 'AUTO-P', '4', '10', physical_location_id=f['warehouse']['id'])
    receipt = get(f, f"goods_receipts/{purchase['physical_document_id']}")
    assert receipt['invoice_id'] == purchase['id'] and receipt['status'] == 'posted'
    assert receipt['lines'][0]['invoice_line_id'] == purchase['lines'][0]['id']
    assert balance(f, f['warehouse']) == 4
    cost_balance(f, '4', '40')
    sale = invoice(f, 'AUTO-S', '2', '35', sale=True, physical_location_id=f['warehouse']['id'])
    delivery = get(f, f"delivery_notes/{sale['physical_document_id']}")
    assert delivery['invoice_id'] == sale['id'] and delivery['status'] == 'posted'
    assert balance(f, f['warehouse']) == 2
    cost_balance(f, '2', '20')
    reverse_stock(f, 'delivery_notes', delivery, expected=400)
    manual = confirm(f, 'delivery_notes', draft(f,'delivery_notes','MANUAL-DELIVERY','1'))
    assert balance(f, f['warehouse']) == 1
    before = Posting.objects.filter(business=f['business']).count()
    invoice(f,'AUTO-NO-STOCK','2','35',sale=True,physical_location_id=f['warehouse']['id'],expected=400)
    assert Posting.objects.filter(business=f['business']).count() == before
    assert balance(f, f['warehouse']) == 1
    cost_balance(f,'2','20')
    reverse_invoice(f,'sales_invoices',sale)
    assert get(f,f"delivery_notes/{delivery['id']}")['status']=='reversed'
    assert balance(f,f['warehouse'])==3
    reverse_invoice(f,'purchase_invoices',purchase,expected=400)
    cost_balance(f,'4','40')
    reverse_stock(f,'delivery_notes',manual)
    reverse_invoice(f,'purchase_invoices',purchase)
    assert get(f,f"goods_receipts/{receipt['id']}")['status']=='reversed'
    assert balance(f,f['warehouse'])==0
    cost_balance(f,'0','0')
    monkeypatch.setattr('apps.common.stock_services.create_invoice_stock',lambda *args,**kwargs: None)
    invoice(f,'BYPASS-AUTO','2','10',day='2026-12-20',physical_location_id=f['warehouse']['id'],expected=409)
    cost_balance(f,'0','0')
    assert get(f,'ledger/trial_balance')['balanced']


@pytest.mark.parametrize(('method','sale_cost','restored_cost','remaining_value'),[
    ('first_in_first_out',30,20,90),('weighted_average_cost',42,28,86),('manual',36,24,88),
])
def test_inventory_notes_restore_cost_and_supplier_lot(valued, method, sale_cost, restored_cost, remaining_value):
    from apps.inventory_items.models import StockCostAllocation

    f = valued
    f['product'] = request(f, f"inventory_items/{f['product']['id']}", {'valuation_method':method}, method='patch',
                           version=f['product']['version'], expected=200)
    item=f['product']['id']
    location=f['warehouse']['id']
    p1=invoice(f,'RET-P1','6','10',day='2026-12-17',physical_location_id=location)
    p2=invoice(f,'RET-P2','4','20',day='2026-12-18',physical_location_id=location)
    if method=='manual':
        request(f,f'inventory_items/{item}/unit_costs',{'effective_date':'2026-12-19','unit_cost_base':'12'})
    sale=invoice(f,'RET-S1','3','35',sale=True,physical_location_id=location)
    assert Decimal(sale['inventory_cost_base'])==sale_cost
    def note(resource, original, qty, price, *, expected=200):
        is_sale=resource=='credit_notes'
        payload=commercial(f,sale=is_sale,reference=resource+'-'+qty,document_date='2026-12-19',lines=[{
            'inventory_item_id':item,'return_invoice_line_id':original['lines'][0]['id'],'quantity':qty,'unit_price':price,
        }],invoice_id=original['id'],physical_location_id=location)
        draft=request(f,resource,payload)
        return request(f,f"{resource}/{draft['id']}/post",{},version=draft['version'],expected=expected)
    credit=note('credit_notes',sale,'2','35')
    assert Decimal(credit['inventory_value_delta_base'])==restored_cost
    assert credit['inventory_return_posting_id']
    assert balance(f,f['warehouse'])==9
    debit=note('debit_notes',p2,'2','20')
    assert Decimal(debit['inventory_value_delta_base'])==-40
    cost_balance(f,'7',str(remaining_value))
    assert balance(f,f['warehouse'])==7
    if method=='first_in_first_out':
        allocation=StockCostAllocation.objects.get(outgoing_layer__debit_note_line__document_id=debit['id'])
        assert str(allocation.lot_layer.purchase_line.document_id)==p2['id']
        assert allocation.quantity==2 and allocation.value_base==40
    note('credit_notes',sale,'3','35',expected=400)
    note('debit_notes',p2,'3','20',expected=400)
    reverse_invoice(f,'credit_notes',credit,expected=400)
    reverse_invoice(f,'debit_notes',debit)
    reverse_invoice(f,'credit_notes',credit)
    cost_balance(f,'7',str(140-sale_cost))
    assert balance(f,f['warehouse'])==7
    reverse_invoice(f,'sales_invoices',get(f,'sales_invoices/'+sale['id']))
    cost_balance(f,'10','140')
    assert balance(f,f['warehouse'])==10
    reverse_invoice(f,'purchase_invoices',get(f,'purchase_invoices/'+p2['id']))
    reverse_invoice(f,'purchase_invoices',get(f,'purchase_invoices/'+p1['id']))
    cost_balance(f,'0','0')
    assert balance(f,f['warehouse'])==0
    assert get(f,'ledger/trial_balance')['balanced']
