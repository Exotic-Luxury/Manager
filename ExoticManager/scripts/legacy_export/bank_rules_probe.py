"""Create ManagerServer receipt/payment rules and source cash transactions in an isolated business."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

from document_presentation_probe import follow
from export import extract
from pilot import EXPENSE, INCOME, set_singleton
from probe import BUSINESS, LEGACY_DLL, create, free_port, request


def run(output:Path,dataset:Path)->None:
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='manager-bank-rules-') as folder:
        origin=f'http://127.0.0.1:{free_port()}'
        with (output/'manager.log').open('w') as log:
            server=subprocess.Popen(['dotnet',str(LEGACY_DLL),'--urls',origin,'--path',folder,'--edition=desktop'],stdout=log,stderr=log)
            try:
                for _ in range(100):
                    try:
                        request(origin,'/api4')
                        break
                    except OSError:
                        time.sleep(.2)
                assert request(origin,'/api4/business',{'name':BUSINESS}) is True
                set_singleton(origin,'base-currency',code='COP',name='Peso colombiano',decimalPlaces=2)
                bank=create(origin,'bank-or-cash-account',name='Banco reglas',code='BANCO')
                revenue=create(origin,'profit-and-loss-statement-account',name='Servicios',code='4100',group=INCOME)
                secondary=create(origin,'profit-and-loss-statement-account',name='Otros ingresos',code='4200',group=INCOME)
                expense=create(origin,'profit-and-loss-statement-account',name='Comisiones',code='5100',group=EXPENSE)
                create(origin,'receipt',date='2026-12-19T00:00:00',reference='R-ORIGINAL',receivedIn=bank,description='ABONO SERVICIO',lines=[{'account':revenue,'amount':70},{'account':secondary,'amount':30}])
                create(origin,'payment',date='2026-12-19T00:00:00',reference='P-ORIGINAL',paidFrom=bank,description='COMISION BANCO',lines=[{'account':expense,'amount':15}])
                html=urlopen(origin+'/').read().decode()
                _,html=follow(origin,html,lambda href,title:href.startswith('/start?'))
                _,html=follow(origin,html,lambda href,title:href.startswith('/settings?'))
                _,rules=follow(origin,html,lambda href,title:href.startswith('/bank-rules?'))
                for kind,value in [('receipt',{'IfBankAccountIs':bank,'AndAmountIs':1,'AndAmountIsAmount':100,'Conditions':[{'AndDescriptionContains':'ABONO'},{'AndDescriptionContains':'SERVICIO'}],'Lines':[{'Account':revenue,'Amount':0,'Percentage':70},{'Account':secondary,'Amount':0,'Percentage':30}]}),('payment',{'IfBankAccountIs':bank,'AndAmountIs':0,'Conditions':[{'AndDescriptionContains':'COMISION'}],'Lines':[{'Account':expense}]})]:
                    _,html=follow(origin,rules,lambda href,title:href.startswith(f'/{kind}-rules?'))
                    url,_=follow(origin,html,lambda href,title:href.startswith(f'/{kind}-rule-form?'))
                    assert urlopen(Request(url,data=json.dumps(value).encode(),method='PUT',headers={'Content-Type':'application/json'})).status==200
                extract(Path(folder)/'Businesses'/(BUSINESS+'.manager'),dataset,'1d2e5ed9-946c-45fd-ad52-4db7ee39c391','Piloto reglas bancarias Manager',None,None,as_of=date(2026,12,19))
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('dataset',type=Path)
    args=parser.parse_args()
    run(args.output,args.dataset)
