"""Read-only latency qualification against a fixed synthetic business in staging."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx
from load import LoadTest, Metrics


def scenarios(seed: dict[str, Any]) -> list[tuple[str, str]]:
    day = seed["date"]
    start = day[:4] + "-01-01"
    return [
        ("customers_page1", "customers/"),
        ("customers_deep_page", "customers/?page=41&page_size=100"),
        ("suppliers", "suppliers/"),
        ("inventory", "inventory_items/"),
        ("services", "non_inventory_items/"),
        ("sales_invoices_25", "sales_invoices/"),
        ("sales_invoices_100", "sales_invoices/?page_size=100"),
        ("purchase_invoices_100", "purchase_invoices/?page_size=100"),
        ("receipts", "receipts/"),
        ("postings", "ledger/postings/"),
        ("audit", "audit/"),
        ("exact_search", f"search/?q={seed['customer_code']}"),
        ("summary", "summary/"),
        ("trial_balance", f"reports/trial_balance/?date_to={day}"),
        ("dashboard", f"reports/dashboard/?date_from={start}&date_to={day}"),
        ("portfolio", f"reports/portfolio/?side=receivable&date_to={day}"),
        (
            "general_ledger",
            f"reports/general_ledger/?account_id={seed['revenue_id']}&date_from={start}&date_to={day}",
        ),
    ]


async def run(args: argparse.Namespace) -> dict[str, Any]:
    seed = json.loads(args.seed.read_text())
    identities = json.loads(args.identities.read_text())
    seed["users"] = identities["users"]
    runner = LoadTest(args.url, args.ca, seed, args.iterations)
    semaphore = asyncio.Semaphore(4)

    async def authenticate(username: str) -> httpx.AsyncClient:
        async with semaphore:
            return await runner.login(username)

    clients = await asyncio.gather(*(authenticate(name) for name in seed["users"]))
    paths = scenarios(seed)
    results = []
    try:
        for concurrency in args.concurrency:
            runner.metrics = Metrics()
            barrier = asyncio.Barrier(concurrency)

            async def read(index: int) -> None:
                client = clients[index % len(clients)]
                await barrier.wait()
                for iteration in range(args.iterations):
                    group, path = paths[(index + iteration) % len(paths)]
                    try:
                        response = await runner.request(client, group, "GET", runner.prefix + path)
                        if group == "trial_balance":
                            assert response.json()["balanced"]
                        if group == "exact_search":
                            assert response.json()["count"] == 1
                    except Exception as exc:
                        runner.metrics.errors.append(f"{group}: {type(exc).__name__}: {exc}")

            started = perf_counter()
            await asyncio.gather(*(read(index) for index in range(concurrency)))
            elapsed = perf_counter() - started
            requests = sum(len(samples) for samples in runner.metrics.samples.values())
            results.append(
                {
                    "concurrency": concurrency,
                    "requests": requests,
                    "seconds": round(elapsed, 2),
                    "requests_per_second": round(requests / elapsed, 2),
                    "statistics": runner.metrics.report(),
                    "errors": runner.metrics.errors,
                }
            )
    finally:
        await asyncio.gather(*(client.aclose() for client in clients))
    return {"business_id": seed["business_id"], "sessions": len(clients), "rounds": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--ca", required=True, type=Path)
    parser.add_argument("--seed", required=True, type=Path, help="Read-only benchmark dataset manifest.")
    parser.add_argument("--identities", required=True, type=Path, help="Synthetic test usernames.")
    parser.add_argument("--concurrency", type=int, nargs="+", default=[20, 40])
    parser.add_argument("--iterations", type=int, default=34)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = asyncio.run(run(args))
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    if any(round_["errors"] for round_ in result["rounds"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
