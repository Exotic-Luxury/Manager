"""Export dated native market prices and movements on either side of revaluation."""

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


def run(output: Path, dataset: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="manager-investment-prices-") as folder, (output / "manager.log").open("w") as log:
        origin = f"http://127.0.0.1:{free_port()}"
        server = subprocess.Popen(
            ["dotnet", str(LEGACY_DLL), "--urls", origin, "--path", folder, "--edition=desktop"],
            stdout=log, stderr=log,
        )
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
            first = create(origin, "investment", name="Fondo con cotizaciones", code="INV-PRICE")
            second = create(origin, "investment", name="Fondo liquidado", code="INV-SOLD")
            capital = create(origin, "balance-sheet-account", name="Capital", group=EQUITY)
            control = get(origin, "balance-sheet-investments-account")["key"]

            def movement(investment: str, when: str, quantity: int, value: int) -> None:
                create(origin, "journal-entry", date=when + "T00:00:00", quantityColumn=True, lines=[
                    {"account": control, "investment": investment, "qty": quantity,
                     "debit": max(value, 0), "credit": max(-value, 0)},
                    {"account": capital, "debit": max(-value, 0), "credit": max(value, 0)},
                ])

            def quote(investment: str, when: str, value: int, **fields: object) -> None:
                create(origin, "investment-market-price", investment=investment, date=when + "T00:00:00",
                       marketPrice=value, **fields)

            movement(first, "2025-12-29", 10, 1000)
            quote(first, "2025-12-30", 120)
            movement(first, "2026-01-02", -4, -400)
            foreign = create(origin, "foreign-currency", code="USD", name="Dólar", decimalPlaces=2)
            quote(first, "2026-01-03", 45, currency=foreign, exchangeRate=2)
            movement(first, "2026-01-04", 2, 200)
            quote(second, "2025-12-28", 50)
            movement(second, "2025-12-29", 2, 100)
            quote(second, "2025-12-30", 60)
            movement(second, "2026-01-03", -2, -100)
            extract(Path(folder) / "Businesses" / (BUSINESS + ".manager"), dataset,
                    "10b42047-c48e-4a9b-8e68-6ef224819fa1", "Piloto valoración histórica de inversiones",
                    None, None, as_of=date(2026, 12, 19))
        finally:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("dataset", type=Path)
    args = parser.parse_args()
    run(args.output, args.dataset)
