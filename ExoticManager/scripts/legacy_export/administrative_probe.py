"""Native folders, client portal configuration, scripts and recurrent invoice."""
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


def run(output: Path, dataset: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="manager-administrative-") as folder:
        origin = f"http://127.0.0.1:{free_port()}"
        with (output / "manager.log").open("w") as log:
            server = subprocess.Popen(["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", folder, "--edition=desktop"], stdout=log, stderr=log)
            try:
                for _ in range(100):
                    try:
                        request(origin, "/api4")
                        break
                    except OSError:
                        time.sleep(.2)
                assert request(origin, "/api4/business", {"name": BUSINESS}) is True
                set_singleton(origin, "base-currency", code="COP", name="Peso colombiano", decimalPlaces=2)
                customer = create(origin, "customer", name="Cliente portal", code="PC-01")
                revenue = create(origin, "profit-and-loss-statement-account", name="Servicios", code="4100", group=INCOME)
                create(origin, "folder", description="Contratos 2026")
                create(origin, "customer-portal", customer=customer, salesQuotes=True, salesOrders=True, salesInvoices=True, creditNotes=True, deliveryNotes=True)
                create(origin, "recurring-sales-invoice", nextIssueDate="2027-01-31T00:00:00", dueDateDays=15, interval=1, periodType=0, monthDay=1, customer=customer, description="Servicio mensual", lines=[{"account":revenue,"qty":1,"salesUnitPrice":100}])
                extract(Path(folder) / "Businesses" / (BUSINESS+".manager"),dataset,"1d2e5ed9-946c-45fd-ad52-4db7ee39c403","Piloto administración Manager",None,None,as_of=date(2026,12,19))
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
