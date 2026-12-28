"""Technical role acceptance against staging using actual authenticated REST sessions."""

from __future__ import annotations

import argparse
import json
import os
import ssl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx


@contextmanager
def session(url: str, ca: Path, username: str) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=url, verify=ssl.create_default_context(cafile=str(ca)),
                      headers={"Origin": url}, timeout=30, trust_env=False) as client:
        client.get("/api/v1/auth/session/").raise_for_status()
        response = client.post("/api/v1/auth/login/", json={
            "username": username, "password": os.environ["QUALIFICATION_PASSWORD"],
        }, headers={"X-CSRFToken": client.cookies["csrftoken"]})
        response.raise_for_status()
        assert response.json()["authenticated"]
        client.headers["X-CSRFToken"] = client.cookies["csrftoken"]
        yield client


def qualify(url: str, ca: Path, seed: dict[str, Any]) -> dict[str, Any]:
    results: dict[str, Any] = {}
    prefix = f"/api/v1/businesses/{seed['business_id']}/"
    outside = f"/api/v1/businesses/{seed['outside_business_id']}/"
    customer = prefix + "customers/" + seed["customer_id"] + "/"

    def expect(label: str, response: httpx.Response, status: int) -> Any:
        results[label] = response.status_code
        assert response.status_code == status, f"{label}: {response.status_code} != {status}"
        return response.json()

    with session(url, ca, seed["viewer"]) as viewer:
        cookies = {cookie.name: cookie for cookie in viewer.cookies.jar}
        assert cookies["sessionid"].secure and cookies["csrftoken"].secure
        assert cookies["sessionid"].has_nonstandard_attr("HttpOnly")
        results["secure_session_and_csrf_cookies"] = True
        expect("viewer_customers", viewer.get(prefix + "customers/"), 200)
        expect("viewer_reports", viewer.get(prefix + "reports/trial_balance/"), 200)
        expect("viewer_write_blocked", viewer.post(prefix + "customers/", json={"name": "Prohibido"}), 403)
        expect("viewer_ledger_hidden", viewer.get(prefix + "ledger/accounts/"), 404)
        expect("viewer_integrations_hidden", viewer.get(prefix + "integrations/events/"), 404)
    with session(url, ca, seed["outsider"]) as outsider:
        expect("outsider_company_blocked", outsider.get(prefix + "customers/"), 404)
        expect("outsider_cross_tenant_id_blocked",
               outsider.get(outside + "customers/" + seed["customer_id"] + "/"), 404)
    with session(url, ca, seed["users"][0]) as editor:
        expect("editor_customer_read", editor.get(customer), 200)
        expect("camel_case_rejected", editor.post(prefix + "customers/", json={"Name": "Prohibido"}), 400)
        expect("duplicate_json_rejected", editor.post(
            prefix + "customers/", content=b'{"name":"a","name":"b"}',
            headers={"Content-Type": "application/json"},
        ), 400)
        expect("missing_version_rejected", editor.patch(customer, json={"name": "Prohibido"}), 428)
        expect("cross_origin_csrf_rejected", editor.post(
            prefix + "customers/", json={"name": "Prohibido"}, headers={"Origin": "https://invalid.example"},
        ), 403)
        exact = expect("strict_search", editor.get(prefix + "search/", params={"q": seed["customer_code"]}), 200)
        assert exact["count"] == 1
        partial = expect("partial_search", editor.get(prefix + "search/", params={"q": seed["customer_code"][:-1]}), 200)
        assert partial["count"] == 0
        folded = expect("case_sensitive_search", editor.get(prefix + "search/", params={"q": seed["customer_code"].lower()}), 200)
        assert folded["count"] == 0
    with session(url, ca, seed["admin"]) as admin:
        expect("admin_ledger_read", admin.get(prefix + "ledger/accounts/"), 200)
        expect("admin_integrations_read", admin.get(prefix + "integrations/events/"), 200)
        assert admin.get("/admin/").status_code == 200
        results["django_admin"] = 200
    return {"checks": results, "passed": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--ca", type=Path, required=True)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = qualify(args.url, args.ca, json.loads(args.seed.read_text()))
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(f"{len(result['checks'])} comprobaciones de aceptación aprobadas.")
