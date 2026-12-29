"""Native ManagerServer header, project and line-level custom fields."""
from __future__ import annotations

import argparse
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path

from export import extract
from pilot import INCOME, set_singleton
from probe import BUSINESS, LEGACY_DLL, create, free_port, request


def run(output:Path,dataset:Path)->None:
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='manager-custom-fields-') as folder:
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
                header=create(origin,'text-custom-field',name='Contrato',placement=['5170f738-cfba-42e3-bb8e-a7d5c5ab66f2','ad12b60b-23bf-4421-94df-8be79cef533e'],description='Código del contrato',displayOnView=True,showAtTheTop=True,position=10)
                serial=create(origin,'text-custom-field',name='Serie',placement=['c37e4421-591a-4440-90ef-c5c9421e7948'],lockedForManualEditing=True,displayOnView=True,excludeFromCopyingOrCloning=True)
                number=create(origin,'number-custom-field',name='Capacidad',placement=['c37e4421-591a-4440-90ef-c5c9421e7948'],displayOnView=True)
                project=create(origin,'project',name='Proyecto contrato',customFields2={'strings':{header:'PROY-123'}})
                customer=create(origin,'customer',name='Cliente contrato')
                revenue=create(origin,'profit-and-loss-statement-account',name='Ingresos',code='4100',group=INCOME,projectEnabled=True)
                create(origin,'sales-invoice',customer=customer,reference='F-CUSTOM',issueDate='2026-12-19T00:00:00',customFields2={'strings':{header:'FV-123'}},lines=[{'account':revenue,'qty':1,'salesUnitPrice':100,'project':project,'customFields2':{'strings':{serial:'SERIE-01'},'decimals':{number:'12.5'}}}])
                extract(Path(folder)/'Businesses'/(BUSINESS+'.manager'),dataset,'1d2e5ed9-946c-45fd-ad52-4db7ee39c393','Piloto campos personalizados Manager',None,None,as_of=date(2026,12,19))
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
