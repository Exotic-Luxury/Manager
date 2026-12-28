"""Generate a disposable ManagerServer credit/debit note reference and normalized ETL fixture."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from export import extract
from pilot import EXPENSE, INCOME, set_singleton
from probe import BUSINESS, LEGACY_DLL, create, format_json, free_port, get, request

SOURCE_ID = "ef8fe013-1c2e-4af0-ba18-2e2f154651a3"


def run(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="manager-notes-") as folder:
        origin = f"http://127.0.0.1:{free_port()}"
        with (output / "manager.log").open("w") as log:
            server = subprocess.Popen(
                ["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", folder, "--edition=desktop"],
                stdout=log,
                stderr=log,
            )
            try:
                for _ in range(100):
                    try:
                        request(origin, "/api4")
                        break
                    except OSError:
                        if server.poll() is not None:
                            raise RuntimeError("ManagerServer terminó.")
                        time.sleep(0.2)
                else:
                    raise RuntimeError("ManagerServer no inició.")
                assert request(origin, "/api4/business", {"name": BUSINESS}) is True
                set_singleton(origin, "base-currency", code="COP", name="Peso colombiano", decimalPlaces=2)
                customer = create(origin, "customer", name="Cliente notas", code="CN")
                supplier = create(origin, "supplier", name="Proveedor notas", code="DN")
                revenue = create(
                    origin, "profit-and-loss-statement-account", name="Ventas", code="4100", group=INCOME
                )
                expense = create(
                    origin, "profit-and-loss-statement-account", name="Gastos", code="5100", group=EXPENSE
                )
                tax = create(origin, "tax-code", name="IVA19", taxRate=2, type=0, rate=19)
                sale = create(
                    origin,
                    "sales-invoice",
                    customer=customer,
                    reference="FV-01",
                    issueDate="2026-12-19T00:00:00",
                    lines=[{"account": revenue, "qty": 1, "salesUnitPrice": 100, "taxCode": tax}],
                )
                purchase = create(
                    origin,
                    "purchase-invoice",
                    supplier=supplier,
                    reference="FC-01",
                    issueDate="2026-12-19T00:00:00",
                    lines=[{"account": expense, "qty": 1, "purchaseUnitPrice": 100, "taxCode": tax}],
                )
                credit = create(
                    origin,
                    "credit-note",
                    customer=customer,
                    salesInvoice=sale,
                    reference="NC-01",
                    issueDate="2026-12-20T00:00:00",
                    description="Ajuste de servicio",
                    lines=[{"account": revenue, "qty": 1, "salesUnitPrice": 20, "taxCode": tax}],
                )
                debit = create(
                    origin,
                    "debit-note",
                    supplier=supplier,
                    purchaseInvoice=purchase,
                    reference="ND-01",
                    issueDate="2026-12-20T00:00:00",
                    description="Ajuste de compra",
                    lines=[{"account": expense, "qty": 1, "purchaseUnitPrice": 10, "taxCode": tax}],
                )
                reports = {
                    kind: get(origin, kind + "-view", key=key, language="en")
                    for kind, key in (
                        ("sales-invoice", sale),
                        ("purchase-invoice", purchase),
                        ("credit-note", credit),
                        ("debit-note", debit),
                    )
                }
                reports.update(
                    {
                        "credit-journal": get(
                            origin, "credit-note-transaction-journal", key=credit, language="en"
                        ),
                        "debit-journal": get(
                            origin, "debit-note-transaction-journal", key=debit, language="en"
                        ),
                    }
                )
                (output / "manager-notes-reports.json").write_text(
                    json.dumps(reports, default=format_json, indent=2)
                )
            finally:
                server.terminate()
                try:
                    server.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
            (database,) = (Path(folder) / "Businesses").glob("*.manager")
            shutil.copyfile(database, output / "notes.manager")
    extract(output / "notes.manager", output / "dataset", SOURCE_ID, "Piloto notas Manager", "COP", None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
