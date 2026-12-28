"""Inject dependency outages and a worker crash only in the staging Compose project."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import secrets
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import perf_counter, sleep
from typing import Any
from uuid import uuid4

import httpx
from recovery import Staging
from uat import session


def wait_until(check: Any, seconds: float = 120) -> Any:
    started = perf_counter()
    while perf_counter() - started < seconds:
        result = check()
        if result:
            return result
        sleep(1)
    raise TimeoutError("La condición de recuperación no se cumplió.")


def qualify(staging: Staging, url: str, ca: Path, seed: dict[str, Any], listen: str,
            certificate: Path, key: Path) -> dict[str, Any]:
    staging.database()
    result: dict[str, Any] = {}
    prefix = f"/api/v1/businesses/{seed['business_id']}/"
    with session(url, ca, seed["admin"]) as client:
        def live() -> int:
            return client.get("/health/live/").status_code

        def ready() -> bool:
            try:
                return client.get("/health/ready/").status_code == 200
            except httpx.HTTPError:
                return False

        def event_for(customer_id: str) -> dict[str, Any]:
            events = client.get(prefix + "integrations/events/", params={"event_type": "customer_created"})
            events.raise_for_status()
            return next(row for row in events.json()["results"] if row["aggregate_id"] == customer_id)

        def customer() -> str:
            code = "P6-REC-" + uuid4().hex[:12]
            response = client.post(prefix + "customers/", json={"name": code, "code": code},
                                   headers={"Idempotency-Key": code})
            response.raise_for_status()
            return str(response.json()["id"])

        try:
            staging.run("stop", "web1")
            responses = [client.get(prefix + "customers/").status_code for _ in range(5)]
            assert responses == [200] * 5
            result["web_replica"] = {"balanced_reads_during_outage": responses}
        finally:
            staging.run("start", "web1")
            wait_until(ready)
        try:
            staging.run("stop", "redis")
            failure = client.get("/health/ready/")
            assert failure.status_code == 503 and failure.json()["redis"] == "unavailable"
            assert live() == 200 and client.get(prefix + "customers/").status_code == 200
            identifier = customer()
            event = event_for(identifier)
            assert event["notified_at"] is None
            started = perf_counter()
            staging.run("start", "redis")
            wait_until(ready)
            wait_until(lambda: event_for(identifier)["notified_at"])
            result["redis"] = {"not_ready_during_outage": 503, "live": 200, "write_committed": True,
                               "durable_event_delivered": True, "recovery_seconds": round(perf_counter() - started, 2)}
        finally:
            staging.run("start", "redis")
        try:
            staging.run("stop", "postgres")
            failure = client.get("/health/ready/")
            assert failure.status_code == 503 and failure.json()["database"] == "unavailable"
            assert live() == 200
            started = perf_counter()
            staging.run("start", "postgres")
            wait_until(ready)
            assert client.get(prefix + "customers/" + identifier + "/").status_code == 200
            result["postgres"] = {"not_ready_during_outage": 503, "live": 200,
                                  "committed_record_preserved": True, "recovery_seconds": round(perf_counter() - started, 2)}
        finally:
            staging.run("start", "postgres")

        messages: list[tuple[dict[str, str], bytes]] = []
        first = threading.Event()
        release = threading.Event()
        secret = secrets.token_hex(24)

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                messages.append(({name.lower(): value for name, value in self.headers.items()}, body))
                if len(messages) == 1:
                    first.set()
                    release.wait(15)
                try:
                    self.send_response(200)
                    self.end_headers()
                except (BrokenPipeError, ConnectionResetError, ssl.SSLError):
                    pass

            def log_message(self, format: str, *args: Any) -> None:
                pass

        server = ThreadingHTTPServer((listen, 8449), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certificate, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        sub_id = None
        try:
            response = client.post(prefix + "integrations/webhook_subscriptions/", json={
                "name": "Recuperación fase 6 " + uuid4().hex[:8],
                "url": "https://host.docker.internal:8449/hook",
                "event_types": ["customer_created"], "secret": secret,
            })
            response.raise_for_status()
            subscription = response.json()
            sub_id = subscription["id"]
            customer_id = customer()
            if not first.wait(25):
                raise TimeoutError("El receptor TLS no recibió la primera entrega.")
            started = perf_counter()
            staging.run("kill", "-s", "SIGKILL", "worker")
            release.set()
            staging.run("start", "worker")

            def completed() -> dict[str, Any] | None:
                deliveries = client.get(prefix + "integrations/deliveries/", params={"subscription_id": sub_id})
                deliveries.raise_for_status()
                rows = deliveries.json()["results"]
                if len(rows) == 1 and rows[0]["status"] == "succeeded":
                    return client.get(prefix + "integrations/deliveries/" + rows[0]["id"] + "/").json()
                return None

            delivery = wait_until(completed, 125)
            assert len(messages) == 2 and delivery["attempts"] == 2
            assert delivery["history"][0]["error"] == "lease_expired"
            assert delivery["history"][1]["status_code"] == 200
            for headers, body in messages:
                expected = hmac.new(secret.encode(), headers["x-exotic-timestamp"].encode() + b"." + body,
                                    hashlib.sha256).hexdigest()
                assert headers["x-exotic-signature"] == "sha256=" + expected
                assert headers["x-exotic-event-id"] == delivery["event_id"]
                assert headers["x-exotic-delivery-id"] == delivery["id"]
                assert json.loads(body)["aggregate_id"] == customer_id
            assert messages[0][1] == messages[1][1]
            result["worker"] = {"attempts": 2, "first_attempt": "lease_expired", "second_attempt_http": 200,
                                "same_event_and_delivery_ids": True, "verified_hmac": True,
                                "recovery_seconds": round(perf_counter() - started, 2)}
        finally:
            release.set()
            staging.run("start", "worker")
            if sub_id:
                path = prefix + "integrations/webhook_subscriptions/" + sub_id + "/"
                current = client.get(path).json()
                client.patch(path, json={"is_active": False}, headers={"If-Match": f'"{current["version"]}"'}).raise_for_status()
            server.shutdown()
            server.server_close()
    return {"checks": result, "passed": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--ca", type=Path, required=True)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--listen", required=True)
    parser.add_argument("--cert", type=Path, required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = qualify(Staging(args.env, True), args.url, args.ca, json.loads(args.seed.read_text()),
                     args.listen, args.cert, args.key)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print("Recuperación de PostgreSQL, Redis y worker verificada.")
