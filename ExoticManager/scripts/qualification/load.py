"""Concurrent HTTP qualification against the HTTPS staging gateway."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import ssl
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any
from uuid import uuid4

import httpx

KEY = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


def validate_keys(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            assert KEY.fullmatch(key), f"Clave JSON incorrecta: {key}"
            validate_keys(child)
    elif isinstance(value, list):
        for child in value:
            validate_keys(child)


def percentile(samples: list[float], proportion: float) -> float:
    return sorted(samples)[max(0, math.ceil(len(samples) * proportion) - 1)]


@dataclass
class Metrics:
    samples: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    errors: list[str] = field(default_factory=list)

    def report(self) -> dict[str, dict[str, float | int]]:
        return {
            group: {
                "requests": len(samples),
                "p50_ms": round(percentile(samples, 0.5), 2),
                "p95_ms": round(percentile(samples, 0.95), 2),
                "p99_ms": round(percentile(samples, 0.99), 2),
                "max_ms": round(max(samples), 2),
            }
            for group, samples in sorted(self.samples.items())
            if samples
        }


class LoadTest:
    def __init__(self, url: str, certificate: Path, seed: dict[str, Any], iterations: int):
        self.url = url.rstrip("/")
        self.tls = ssl.create_default_context(cafile=str(certificate))
        self.seed = seed
        self.iterations = iterations
        self.password = os.environ["QUALIFICATION_PASSWORD"]
        self.run = uuid4().hex[:12]
        self.metrics = Metrics()
        self.prefix = f"/api/v1/businesses/{seed['business_id']}/"
        self.created_ids: list[str] = []
        self.posted_ids: list[str] = []

    async def login(self, username: str) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            base_url=self.url,
            verify=self.tls,
            timeout=30,
            limits=httpx.Limits(max_connections=25, max_keepalive_connections=5),
            headers={"Origin": self.url},
            follow_redirects=False,
            trust_env=False,
        )
        try:
            await self.request(client, "login", "GET", "/api/v1/auth/session/")
            csrf = client.cookies.get("csrftoken")
            response = await self.request(
                client,
                "login",
                "POST",
                "/api/v1/auth/login/",
                expected=(200,),
                json={"username": username, "password": self.password},
                headers={"X-CSRFToken": csrf or ""},
            )
            assert response.json()["authenticated"] is True
            return client
        except BaseException:
            await client.aclose()
            raise

    async def request(
        self,
        client: httpx.AsyncClient,
        group: str,
        method: str,
        path: str,
        *,
        expected: tuple[int, ...] = (200,),
        **kwargs: Any,
    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}))
        if method not in ("GET", "HEAD") and "X-CSRFToken" not in headers:
            headers["X-CSRFToken"] = client.cookies.get("csrftoken") or ""
        started = perf_counter()
        try:
            response = await client.request(method, path, headers=headers, **kwargs)
            assert response.status_code in expected, f"{method} {path}: HTTP {response.status_code}"
            if response.status_code != 204:
                validate_keys(response.json())
            return response
        finally:
            self.metrics.samples[group].append((perf_counter() - started) * 1000)

    async def customer(self, client: httpx.AsyncClient, index: int, iteration: int) -> None:
        code = f"P6-{self.run}-{index:02d}-{iteration:03d}"
        payload = {"name": f"Calificación {code}", "code": code}
        first = await self.request(
            client,
            "crud_write",
            "POST",
            self.prefix + "customers/",
            expected=(201,),
            json=payload,
            headers={"Idempotency-Key": code},
        )
        row = first.json()
        self.created_ids.append(row["id"])
        updated = await self.request(
            client,
            "crud_write",
            "PATCH",
            self.prefix + "customers/" + row["id"] + "/",
            json={"name": row["name"] + " editado"},
            headers={"If-Match": f'"{row["version"]}"'},
        )
        assert updated.json()["version"] == row["version"] + 1

    async def mixed(self, client: httpx.AsyncClient, index: int, barrier: asyncio.Barrier) -> None:
        lists = ["customers", "sales_invoices", "non_inventory_items", "suppliers", "receipts"]
        await barrier.wait()
        for iteration in range(self.iterations):
            try:
                operation = (index + iteration) % 10
                if operation in (0, 1, 2, 3, 4):
                    page = 1 + (index % 3)
                    result = await self.request(
                        client, "paginated_list", "GET", self.prefix + lists[operation] + f"/?page={page}"
                    )
                    assert 0 < len(result.json()["results"]) <= 25
                elif operation == 5:
                    result = await self.request(
                        client,
                        "exact_search",
                        "GET",
                        self.prefix + "search/",
                        params={"q": self.seed["customer_code"]},
                    )
                    assert result.json()["count"] == 1
                elif operation == 6:
                    result = await self.request(
                        client, "detail", "GET", self.prefix + "customers/" + self.seed["customer_id"] + "/"
                    )
                    assert result.json()["id"] == self.seed["customer_id"]
                elif operation in (7, 8):
                    await self.customer(client, index, iteration)
                else:
                    result = await self.request(
                        client,
                        "financial_report",
                        "GET",
                        self.prefix + "reports/trial_balance/",
                        params={"date_to": self.seed["date"]},
                    )
                    assert result.json()["balanced"]
            except Exception as exc:
                self.metrics.errors.append(
                    f"usuario {index}, operación {iteration}: {type(exc).__name__}: {exc}"
                )

    async def financial(self, client: httpx.AsyncClient, index: int, barrier: asyncio.Barrier) -> None:
        reference = f"P6-FV-{self.run}-{index:02d}"
        await barrier.wait()
        try:
            result = await self.request(
                client,
                "financial_create",
                "POST",
                self.prefix + "sales_invoices/",
                expected=(201,),
                headers={"Idempotency-Key": reference},
                json={
                    "party_id": self.seed["customer_id"],
                    "currency_id": self.seed["currency_id"],
                    "document_date": self.seed["date"],
                    "reference": reference,
                    "description": "Facturación simultánea fase 6",
                    "lines": [
                        {
                            "non_inventory_item_id": self.seed["service_id"],
                            "quantity": "1",
                            "unit_price": "100",
                        }
                    ],
                },
            )
            invoice = result.json()
            posted = await self.request(
                client,
                "financial_post",
                "POST",
                self.prefix + f"sales_invoices/{invoice['id']}/post/",
                headers={"If-Match": f'"{invoice["version"]}"'},
                json={},
            )
            assert posted.json()["status"] == "posted" and posted.json()["reference"] == reference
            self.posted_ids.append(invoice["id"])
        except Exception as exc:
            self.metrics.errors.append(f"facturación {index}: {type(exc).__name__}: {exc}")

    async def races(self, client: httpx.AsyncClient) -> dict[str, Any]:
        code = f"P6-RACE-{self.run}"
        payload = {"name": "Solicitud concurrente", "code": code}
        tasks = [
            self.request(
                client,
                "idempotency_race",
                "POST",
                self.prefix + "customers/",
                expected=(201,),
                headers={"Idempotency-Key": code},
                json=payload,
            )
            for _ in range(10)
        ]
        responses = await asyncio.gather(*tasks)
        reference = responses[0].json()
        assert len({row.json()["id"] for row in responses}) == 1
        path = self.prefix + f"customers/{reference['id']}/"
        responses = await asyncio.gather(
            *[
                self.request(
                    client,
                    "optimistic_race",
                    "PATCH",
                    path,
                    expected=(200, 412),
                    headers={"If-Match": f'"{reference["version"]}"'},
                    json={"name": "Edición " + str(i)},
                )
                for i in range(2)
            ]
        )
        statuses = sorted(row.status_code for row in responses)
        assert statuses == [200, 412], statuses
        return {"idempotency_requests": 10, "unique_created_ids": 1, "optimistic_statuses": statuses}

    async def run_test(self) -> dict[str, Any]:
        semaphore = asyncio.Semaphore(4)

        async def authenticate(username: str) -> httpx.AsyncClient:
            async with semaphore:
                return await self.login(username)

        clients = await asyncio.gather(*(authenticate(username) for username in self.seed["users"]))
        started = perf_counter()
        try:
            mixed_start = asyncio.Barrier(len(clients))
            await asyncio.gather(*(self.mixed(client, i, mixed_start) for i, client in enumerate(clients)))
            elapsed = perf_counter() - started
            mixed_requests = sum(len(v) for k, v in self.metrics.samples.items() if k != "login")
            financial_start = asyncio.Barrier(len(clients))
            await asyncio.gather(
                *(self.financial(client, i, financial_start) for i, client in enumerate(clients))
            )
            races = await self.races(clients[0])
        finally:
            await asyncio.gather(*(client.aclose() for client in clients))
        report = self.metrics.report()
        expected_customers = sum(
            1
            for i in range(len(clients))
            for iteration in range(self.iterations)
            if (i + iteration) % 10 in (7, 8)
        )
        criteria = {
            "ordinary_list_p95_le_300ms": report["paginated_list"]["p95_ms"] <= 300,
            "ordinary_crud_p95_le_700ms": report["crud_write"]["p95_ms"] <= 700,
            "zero_unexpected_errors": not self.metrics.errors,
            "unique_customer_writes": len(set(self.created_ids)) == expected_customers,
            "all_financial_posts": len(set(self.posted_ids)) == len(clients),
        }
        return {
            "run_id": self.run,
            "users": len(clients),
            "iterations_per_user": self.iterations,
            "mixed_seconds": round(elapsed, 2),
            "mixed_requests": mixed_requests,
            "mixed_requests_per_second": round(mixed_requests / elapsed, 2),
            "statistics": report,
            "criteria": criteria,
            "created_customers": len(self.created_ids),
            "posted_invoices": len(self.posted_ids),
            "races": races,
            "errors": self.metrics.errors,
            "passed": all(criteria.values()),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--ca", type=Path, required=True)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=40)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    test = LoadTest(args.url, args.ca, json.loads(args.seed.read_text()), args.iterations)
    results = asyncio.run(test.run_test())
    args.output.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps(results, ensure_ascii=False))
    if not results["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
