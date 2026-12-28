from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from test_documents import (
    commercial,
    get,
    request,
    trade,  # noqa: F401
)
from test_finance import finance  # noqa: F401

from apps.ledger.models import Posting, PostingLine
from apps.legacy_import.dataset import read_snapshot
from apps.legacy_import.reconciliation import reconcile
from apps.legacy_import.services import load_snapshot
from apps.projects.models import Project
from apps.projects.services import project_performance
from apps.users.models import User

pytestmark = pytest.mark.django_db(transaction=True)


def test_project_budget_postings_and_reversals(trade, monkeypatch):  # noqa: F811
    f = trade
    project=request(f,'projects',{'code':'PR-1','name':'Proyecto piloto'})
    other=request(f,'projects',{'code':'PR-2','name':'Otro proyecto'})
    budget=request(f,'project_budgets',{'project_id':project['id'],'start_date':'2026-12-01','end_date':'2026-12-31',
            'planned_income_base':'150','planned_expenses_base':'50','description':'Diciembre'})
    assert request(f,'project_budgets',{'project_id':project['id']},method='get',expected=200)['results'][0]['id']==budget['id']
    def post_invoice(ref,sale,amount,project_id):
        resource='sales_invoices' if sale else 'purchase_invoices'
        document=request(f,resource,commercial(f,sale=sale,reference=ref,lines=[{'non_inventory_item_id':f['item']['id'],
                   'quantity':'1','unit_price':amount,'project_id':project_id}]))
        return request(f,f"{resource}/{document['id']}/post",{},version=document['version'],expected=200)
    sale=post_invoice('PROJ-S',True,'100',project['id'])
    post_invoice('PROJ-P',False,'40',project['id'])
    post_invoice('OTHER',True,'50',other['id'])
    path='projects/'+project['id']+'/performance'
    report=request(f,path,{'date_from':'2026-12-01','date_to':'2026-12-31'},method='get',expected=200)
    assert Decimal(report['income_base'])==100 and Decimal(report['expenses_base'])==40 and Decimal(report['net_income_base'])==60
    assert report['budget']['id']==budget['id']
    assert Decimal(report['income_variance_base'])==-50 and Decimal(report['expense_variance_base'])==10
    assert len(report['accounts'])==2
    assert PostingLine.objects.filter(business=f['business'],project_id=project['id']).count()==2
    journal=request(f,'journal_entries',{'entry_date':'2026-12-19','description':'Costo proyecto','lines':[
        {'account_id':f['cost']['id'],'currency_id':str(f['base'].pk),'debit':'5','credit':'0','project_id':project['id']},
        {'account_id':f['capital']['id'],'currency_id':str(f['base'].pk),'debit':'0','credit':'5'},
    ]})
    journal=request(f,f"journal_entries/{journal['id']}/post",{},version=journal['version'],expected=200)
    assert Decimal(request(f,path,{'date_to':'2026-12-19'},method='get',expected=200)['net_income_base'])==55
    # A project allocation is part of the accounting source; an omitted posting dimension must roll back.
    from apps.ledger import services
    prepare=services.prepare_lines
    def omit_project(*args,**kwargs):
        lines=prepare(*args,**kwargs)
        for line in lines:
            line.project_id=None
        return lines
    monkeypatch.setattr(services,'prepare_lines',omit_project)
    draft=request(f,'sales_invoices',commercial(f,sale=True,reference='SQL-PROJ',lines=[{'non_inventory_item_id':f['item']['id'],
                  'quantity':'1','unit_price':'10','project_id':project['id']}]))
    request(f,f"sales_invoices/{draft['id']}/post",{},version=draft['version'],expected=409)
    monkeypatch.setattr(services,'prepare_lines',prepare)
    project=request(f,'projects/'+project['id'],{'is_active':False},method='patch',version=project['version'],expected=200)
    request(f,f"sales_invoices/{sale['id']}/reverse",{'effective_date':'2026-12-20','reason':'Corrección'},version=sale['version'],expected=200)
    report=request(f,path,{'date_from':'2026-12-01','date_to':'2026-12-31'},method='get',expected=200)
    assert Decimal(report['income_base'])==0 and Decimal(report['net_income_base'])==-45
    assert get(f,'ledger/trial_balance')['balanced']
    reversal=Posting.objects.get(source__document_id=sale['id'],reversal_of__isnull=False)
    assert reversal.lines.filter(project_id=project['id']).count()==1


def test_manager_projects_import_and_official_report():
    snapshot=read_snapshot(Path(__file__).parent/'fixtures/legacy_projects')
    actor=User.objects.create_superuser('project_etl',password='test-only-operator-password')
    target=UUID('1d2e5ed9-946c-45fd-ad52-4db7ee39c388')
    run=load_snapshot(snapshot,target,actor)
    assert run.status=='reconciled'
    original=Project.objects.get(business=run.business,name='Proyecto piloto')
    report=project_performance(original,None,date(2026,12,19))
    assert (report.income_base,report.expenses_base,report.net_income_base)==(100,40,60)
    assert PostingLine.objects.filter(business=run.business,project=original).count()==2
    result=reconcile(run,date(2026,12,19))
    assert result['matches'] and result['official_projects_verified']
    assert load_snapshot(snapshot,target,actor).pk==run.pk


def test_project_assignment_cost_of_sales_and_cash(trade):  # noqa: F811
    from test_documents import cash

    f=trade
    project=request(f,'projects',{'code':'COST','name':'Proyecto costos'})
    asset_group=request(f,'ledger/account_groups',{'code':'ST','name':'Inventarios','kind':'asset'})
    inventory=request(f,'ledger/accounts',{'code':'ST','name':'Inventario','group_id':asset_group['id'],'role':'inventory'})
    item=request(f,'inventory_items',{'item_code':'PROJ-SKU','name':'Producto','inventory_account_id':inventory['id'],
                 'sales_account_id':f['revenue']['id'],'cost_account_id':f['cost']['id']})
    def invoice(resource, sale, qty, price):
        draft=request(f,resource,commercial(f,sale=sale,lines=[{'inventory_item_id':item['id'],'quantity':qty,'unit_price':price,'project_id':project['id']}]))
        return request(f,f"{resource}/{draft['id']}/post",{},version=draft['version'],expected=200)
    invoice('purchase_invoices',False,'4','10')
    sale=invoice('sales_invoices',True,'2','50')
    path='projects/'+project['id']+'/performance'
    result=request(f,path,{'date_to':'2026-12-19'},method='get',expected=200)
    assert Decimal(result['income_base'])==100 and Decimal(result['expenses_base'])==20
    note=request(f,'credit_notes',commercial(f,sale=True,invoice_id=sale['id'],lines=[{'inventory_item_id':item['id'],
        'return_invoice_line_id':sale['lines'][0]['id'],'quantity':'1','unit_price':'50','project_id':project['id']}]))
    request(f,f"credit_notes/{note['id']}/post",{},version=note['version'],expected=200)
    payment=cash(f,lines=[{'account_id':f['cost']['id'],'amount':'7','project_id':project['id']}])
    request(f,f"payments/{payment['id']}/post",{},version=payment['version'],expected=200)
    result=request(f,path,{'date_to':'2026-12-20'},method='get',expected=200)
    assert Decimal(result['income_base'])==50 and Decimal(result['expenses_base'])==17 and Decimal(result['net_income_base'])==33
