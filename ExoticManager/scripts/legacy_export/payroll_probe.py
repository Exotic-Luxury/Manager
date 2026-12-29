"""Native ManagerServer payroll and reimbursement qualification dataset."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path

from export import extract
from pilot import EQUITY, EXPENSE, set_singleton
from probe import BUSINESS, LEGACY_DLL, create, format_json, free_port, get, request

LIABILITY="ed5a19f6-12c5-45cc-b4b7-4e79f7ef50bc"


def run(output:Path,dataset:Path)->None:
    output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="manager-payroll-") as folder:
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
                employee=create(origin,"employee",name="Persona piloto",code="E-01")
                payer=create(origin,"expense-claims-payer",name="Acreedor piloto")
                expense=create(origin,"profit-and-loss-statement-account",name="Gastos",code="5100",group=EXPENSE)
                liability=create(origin,"balance-sheet-account",name="Retenciones",code="2200",group=LIABILITY)
                capital=create(origin,"balance-sheet-account",name="Capital",code="3100",group=EQUITY)
                earning=create(origin,"payslip-earnings-item",name="Salario",expenseAccount=expense)
                deduction=create(origin,"payslip-deduction-item",name="Deducción",account=liability)
                contribution=create(origin,"payslip-contribution-item",name="Aporte",expenseAccount=expense,liabilityAccount=liability)
                create(origin,"payslip",date="2026-12-18T00:00:00",reference="NOM-1",employee=employee,
                    earnings=[{"item":earning,"units":1,"unitPrice":1000}],deductions=[{"item":deduction,"deductionAmount":100}],contributions=[{"item":contribution,"contributionAmount":200}])
                create(origin,"expense-claim",date="2026-12-18T00:00:00",reference="RE-1",paidBy=employee,payee="Comercio",lines=[{"account":expense,"qty":1,"purchaseUnitPrice":20}])
                create(origin,"expense-claim",date="2026-12-18T00:00:00",reference="RE-2",paidBy=payer,payee="Comercio",lines=[{"account":expense,"qty":1,"purchaseUnitPrice":100}])
                clearing=get(origin,"balance-sheet-employee-clearing-account")["key"]
                expense_claims=get(origin,"balance-sheet-expense-claims-account")["key"]
                create(origin,"journal-entry",date="2026-12-19T00:00:00",reference="REEMBOLSO",narration="Reembolso parcial",lines=[{"account":clearing,"employee":employee,"debit":200},{"account":expense_claims,"expenseClaimPayer":payer,"debit":30},{"account":capital,"credit":230}])
                extract(Path(folder)/"Businesses"/(BUSINESS+".manager"),dataset,"1d2e5ed9-946c-45fd-ad52-4db7ee39c397","Piloto nómina Manager",None,None,as_of=date(2026,12,19))
                reports={}
                for resource in ["employee-summary","expense-claims-summary","payslip-summary"]:
                    key=create(origin,resource,**({"employee":employee} if resource=="employee-summary" else {}),fromDate="0001-01-01T00:00:00",toDate="2026-12-19T00:00:00")
                    reports[resource]=get(origin,resource+"-view",key=key,language="en")
                (output/"manager-payroll-reports.json").write_text(json.dumps(reports,default=format_json,indent=2))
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
