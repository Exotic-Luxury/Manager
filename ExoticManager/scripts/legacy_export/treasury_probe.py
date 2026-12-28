"""Create a disposable ManagerServer fixture with a transfer cleared on different dates."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from export import extract
from pilot import EQUITY, set_singleton
from probe import BUSINESS, LEGACY_DLL, create, format_json, free_port, get, request

SOURCE_ID = "7dbe921f-42c4-4e2e-aabd-6ac2c578fa03"


def run(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="manager-treasury-") as folder:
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
                capital = create(origin, "balance-sheet-account", name="Capital", code="3100", group=EQUITY)
                gl = get(origin, "balance-sheet-cash-at-bank-account")["key"]
                bank_a = create(origin, "bank-or-cash-account", name="Banco A", code="A")
                bank_b = create(origin, "bank-or-cash-account", name="Banco B", code="B")
                create(
                    origin,
                    "journal-entry",
                    date="2026-12-19T00:00:00",
                    reference="AS-01",
                    narration="Aporte 100",
                    lines=[
                        {"account": gl, "bankOrCashAccount": bank_a, "debit": 100},
                        {"account": capital, "credit": 100},
                    ],
                )
                transfer = create(
                    origin,
                    "inter-account-transfer",
                    date="2026-12-20T00:00:00",
                    reference="TR-EXACT",
                    description="Transferencia 30",
                    paidFrom=bank_a,
                    receivedIn=bank_b,
                    creditAmount=30,
                    debitAmount=30,
                    creditClearStatus=1,
                    creditClearDate="2026-12-21T00:00:00",
                    debitClearStatus=0,
                )
                rec_a = create(
                    origin,
                    "bank-reconciliation",
                    bankAccount=bank_a,
                    date="2026-12-20T00:00:00",
                    statementBalance=100,
                )
                rec_b = create(
                    origin,
                    "bank-reconciliation",
                    bankAccount=bank_b,
                    date="2026-12-20T00:00:00",
                    statementBalance=30,
                )
                rec_next = create(
                    origin,
                    "bank-reconciliation",
                    bankAccount=bank_a,
                    date="2026-12-21T00:00:00",
                    statementBalance=70,
                )
                reports = {
                    "transfer": get(origin, "inter-account-transfer-view", key=transfer, language="en"),
                    "journal": get(
                        origin, "inter-account-transfer-transaction-journal", key=transfer, language="en"
                    ),
                    "reconciliations": [
                        get(origin, "bank-reconciliation-view", key=key, language="en")
                        for key in (rec_a, rec_b, rec_next)
                    ],
                }
                (output / "manager-treasury-reports.json").write_text(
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
            shutil.copyfile(database, output / "treasury.manager")
    extract(
        output / "treasury.manager", output / "dataset", SOURCE_ID, "Piloto tesorería Manager", "COP", None
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
