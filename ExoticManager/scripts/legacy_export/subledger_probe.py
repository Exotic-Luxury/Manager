"""Native ManagerServer investment, capital and special-account movements."""
from __future__ import annotations

import argparse
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path

from export import extract
from pilot import EQUITY, set_singleton
from probe import BUSINESS, LEGACY_DLL, create, free_port, get, request

ASSET="4c05c221-ca57-4c7c-be62-115669302ed4"


def run(output:Path,dataset:Path)->None:
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="manager-subledger-") as folder:
        origin=f"http://127.0.0.1:{free_port()}"
        with (output/"manager.log").open("w") as log:
            server=subprocess.Popen(["dotnet",str(LEGACY_DLL),"--urls",origin,"--path",folder,"--edition=desktop"],stdout=log,stderr=log)
            try:
                for _ in range(100):
                    try:
                        request(origin,"/api4")
                        break
                    except OSError:
                        time.sleep(.2)
                assert request(origin,"/api4/business",{"name":BUSINESS}) is True
                set_singleton(origin,"base-currency",code="COP",name="Peso colombiano",decimalPlaces=2)
                inv=create(origin,"investment",name="Fondo piloto",code="INV-1")
                owner=create(origin,"capital-account",name="Socio piloto",code="SOC-1")
                category=create(origin,"sub-account",name="Aportes")
                special=create(origin,"special-account",name="Préstamo piloto",code="ESP-1")
                cap=create(origin,"balance-sheet-account",name="Capital externo",group=EQUITY)
                inv_control=get(origin,"balance-sheet-investments-account")["key"]
                cap_control=get(origin,"balance-sheet-capital-accounts-account")["key"]
                special_control=get(origin,"balance-sheet-special-accounts-account")["key"]
                set_singleton(origin,"balance-sheet-special-accounts-account",group=ASSET)
                create(origin,"journal-entry",date="2026-12-18T00:00:00",reference="INV-1",quantityColumn=True,narration="Adquisición inversión",lines=[{"account":inv_control,"investment":inv,"qty":10,"debit":1000},{"account":cap,"credit":1000}])
                create(origin,"journal-entry",date="2026-12-18T00:00:00",reference="CAP-1",narration="Aporte socio",lines=[{"account":cap,"debit":300},{"account":cap_control,"capitalAccount":owner,"subAccount":category,"credit":300}])
                create(origin,"journal-entry",date="2026-12-19T00:00:00",reference="ESP-1",narration="Préstamo",lines=[{"account":special_control,"specialAccount":special,"debit":200},{"account":cap,"credit":200}])
                extract(Path(folder)/"Businesses"/(BUSINESS+".manager"),dataset,"1d2e5ed9-946c-45fd-ad52-4db7ee39c399","Piloto submayores Manager",None,None,as_of=date(2026,12,19))
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("dataset",type=Path)
    args=parser.parse_args()
    run(args.output,args.dataset)
