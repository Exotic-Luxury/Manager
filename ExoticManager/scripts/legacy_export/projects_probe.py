"""Create an isolated ManagerServer project with independent income and expense reporting."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path

from export import extract
from pilot import EXPENSE, INCOME, set_singleton
from probe import BUSINESS, LEGACY_DLL, create, format_json, free_port, get, request


def run(output: Path, dataset: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="manager-projects-") as folder:
        origin = f"http://127.0.0.1:{free_port()}"
        with (output / "manager.log").open("w") as log:
            server = subprocess.Popen(["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", folder, "--edition=desktop"],
                                      stdout=log, stderr=log)
            try:
                for _ in range(100):
                    try:
                        request(origin, "/api4")
                        break
                    except OSError:
                        if server.poll() is not None:
                            raise RuntimeError("ManagerServer terminó.")
                        time.sleep(.2)
                else:
                    raise RuntimeError("ManagerServer no inició.")
                assert request(origin, "/api4/business", {"name": BUSINESS}) is True
                set_singleton(origin, "base-currency", code="COP", name="Peso colombiano", decimalPlaces=2)
                project = create(origin, "project", name="Proyecto piloto")
                customer = create(origin, "customer", name="Cliente proyecto")
                supplier = create(origin, "supplier", name="Proveedor proyecto")
                revenue = create(origin, "profit-and-loss-statement-account", name="Servicios", code="4100", group=INCOME, projectEnabled=True)
                expense = create(origin, "profit-and-loss-statement-account", name="Honorarios", code="5100", group=EXPENSE, projectEnabled=True)
                create(origin,"sales-invoice",customer=customer,reference="P-FV",issueDate="2026-12-19T00:00:00",
                       lines=[{"account":revenue,"qty":1,"salesUnitPrice":100,"project":project}])
                create(origin,"purchase-invoice",supplier=supplier,reference="P-FC",issueDate="2026-12-19T00:00:00",
                       lines=[{"account":expense,"qty":1,"purchaseUnitPrice":40,"project":project}])
                create(origin,"sales-invoice",customer=customer,reference="SIN-PROYECTO",issueDate="2026-12-19T00:00:00",
                       lines=[{"account":revenue,"qty":1,"salesUnitPrice":50}])
                report = get(origin,"project-profit-and-loss-statement-view",key=project,language="en")
                (output / "manager-project-report.json").write_text(json.dumps(report, default=format_json, indent=2))
                extract(Path(folder)/"Businesses"/(BUSINESS+".manager"),dataset,"1d2e5ed9-946c-45fd-ad52-4db7ee39c387",
                        "Piloto proyectos Manager",None,None,as_of=date(2026,12,19))
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("dataset",type=Path)
    args=parser.parse_args()
    run(args.output,args.dataset)
