"""Native ManagerServer fixed and intangible assets with acquisition and periodic expenses."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path

from export import extract
from pilot import EQUITY, set_singleton
from probe import BUSINESS, LEGACY_DLL, create, format_json, free_port, get, request


def run(output:Path,dataset:Path)->None:
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='manager-assets-') as folder:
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
                fixed=create(origin,'fixed-asset',itemName='Máquina piloto',itemCode='M-01',depreciationRate=20)
                intangible=create(origin,'intangible-asset',itemName='Licencia piloto',itemCode='I-01',amortizationRate=25)
                capital=create(origin,'balance-sheet-account',name='Capital',code='3100',group=EQUITY)
                fixed_cost=get(origin,'balance-sheet-fixed-assets-at-cost-account')['key']
                intangible_cost=get(origin,'balance-sheet-intangible-assets-at-cost-account')['key']
                create(origin,'journal-entry',date='2026-12-18T00:00:00',reference='A-ORIGINAL',narration='Adquisición activos',lines=[{'account':fixed_cost,'fixedAsset':fixed,'debit':1000},{'account':intangible_cost,'intangibleAsset':intangible,'debit':600},{'account':capital,'credit':1600}])
                create(origin,'depreciation-entry',date='2026-12-19T00:00:00',reference='DEP-ORIGINAL',lines=[{'fixedAsset':fixed,'amount':200}])
                create(origin,'amortization-entry',date='2026-12-19T00:00:00',reference='AMO-ORIGINAL',lines=[{'intangibleAsset':intangible,'amount':100}])
                reports={'fixed':get(origin,'fixed-asset-view',key=fixed,language='en'),'intangible':get(origin,'intangible-asset-view',key=intangible,language='en')}
                (output/'manager-assets-reports.json').write_text(json.dumps(reports,default=format_json,indent=2))
                extract(Path(folder)/'Businesses'/(BUSINESS+'.manager'),dataset,'1d2e5ed9-946c-45fd-ad52-4db7ee39c395','Piloto activos Manager',None,None,as_of=date(2026,12,19))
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
