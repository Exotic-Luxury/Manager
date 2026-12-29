"""Exercise native document footers and mail templates in a separate ManagerServer business."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import time
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from export import extract
from pilot import INCOME, set_singleton
from probe import BUSINESS, LEGACY_DLL, create, free_port, get, request


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.href=None
        self.text=''
        self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            self.href=dict(attrs).get('href')
            self.text=''
    def handle_data(self,data):
        if self.href:
            self.text+=data
    def handle_endtag(self,tag):
        if tag=='a' and self.href:
            self.links.append((self.href,' '.join(self.text.split())))
            self.href=None

def follow(origin,html,match):
    links=Links()
    links.feed(html)
    matches=[href for href,title in links.links if match(href,title)]
    if not matches:
        raise RuntimeError(f'No se encontró enlace: {links.links}')
    url=urljoin(origin,matches[0])
    return url,urlopen(url).read().decode()


def run(output:Path,dataset:Path)->None:
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='manager-document-presentation-') as folder:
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
                customer=create(origin,'customer',name='Cliente correo',email='cliente@example.test')
                revenue=create(origin,'profit-and-loss-statement-account',name='Ventas',code='4100',group=INCOME)
                footer=create(origin,'sales-invoice-footer',name='Condiciones',content='<p>Pago a 30 días.</p><p>Gracias por su compra.</p>')
                footer2=create(origin,'sales-invoice-footer',name='Contacto',content='<p>Contabilidad: contacto@example.test</p>')
                invoice=create(origin,'sales-invoice',customer=customer,reference='CORREO-1',issueDate='2026-12-19T00:00:00',hasSalesInvoiceFooters=True,salesInvoiceFooters=[footer,footer2],lines=[{'account':revenue,'qty':1,'salesUnitPrice':100}])
                (output/'invoice.json').write_text(json.dumps(get(origin,'sales-invoice',key=invoice),default=str))
                html=urlopen(origin+'/').read().decode()
                _,html=follow(origin,html,lambda href,title:href.startswith('/start?'))
                _,html=follow(origin,html,lambda href,title:href.startswith('/settings?'))
                _,html=follow(origin,html,lambda href,title:'Email Settings' in title)
                _,html=follow(origin,html,lambda href,title:'Email Templates' in title)
                url,html=follow(origin,html,lambda href,title:href.startswith('/email-template-for-sales-invoice-form?'))
                body=json.dumps({'Subject':'Factura {InvoiceNumber}','MessageBody':'Hola {CustomerName}, total {TotalAmount}.'}).encode()
                assert urlopen(Request(url,data=body,method='PUT',headers={'Content-Type':'application/json'})).status==200
                extract(Path(folder)/'Businesses'/(BUSINESS+'.manager'),dataset,'1d2e5ed9-946c-45fd-ad52-4db7ee39c389','Piloto plantillas Manager',None,None,as_of=date(2026,12,19))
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
