"""Native late fee, billable hours and withholding certificate."""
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
    with tempfile.TemporaryDirectory(prefix="manager-charges-") as folder:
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
                set_singleton(origin,"withholding-tax",withholdingTaxReceivable=True)
                customer=create(origin,"customer",name="Cliente servicios",code="CS-01")
                revenue=create(origin,"profit-and-loss-statement-account",name="Servicios",code="4100",group=INCOME)
                invoice=create(origin,"sales-invoice",reference="FV-MORA",customer=customer,issueDate="2026-12-16T00:00:00",withholdingTax=True,withholdingTaxType=1,withholdingTaxAmount=20,lines=[{"account":revenue,"qty":1,"salesUnitPrice":200}])
                create(origin,"late-payment-fee",date="2026-12-18T00:00:00",customer=customer,salesInvoice=invoice,amount=10)
                create(origin,"billable-time",date="2026-12-15T00:00:00",customer=customer,description="Asesoría",hourlyRate=40,timeSpent=2,timeSpentMinutes=30,status=1,salesInvoice=invoice)
                create(origin,"billable-time",date="2026-12-19T00:00:00",customer=customer,description="Pendiente",hourlyRate=40,timeSpent=1,timeSpentMinutes=0,status=0)
                create(origin,"withholding-tax-receipt",date="2026-12-19T00:00:00",customer=customer,amount=12,description="Certificado parcial")
                extract(Path(folder)/"Businesses"/(BUSINESS+".manager"),dataset,"1d2e5ed9-946c-45fd-ad52-4db7ee39c401","Piloto servicios Manager",None,None,as_of=date(2026,12,19))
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
