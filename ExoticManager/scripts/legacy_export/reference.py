"""Read official accrual reports from a restored, disposable ManagerServer database."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from probe import BUSINESS, create, free_port, get, request
from trade_probe import total

ASSETS = "4c05c221-ca57-4c7c-be62-115669302ed4"
LIABILITIES = "ed5a19f6-12c5-45cc-b4b7-4e79f7ef50bc"
EQUITY = "9275ff4c-4cff-41d0-b7b5-f31c783f03d8"
DOCUMENTS = {"sales_quote", "purchase_quote", "sales_order", "purchase_order", "purchase_invoice", "sales_invoice", "payment", "receipt", "credit_note", "debit_note"}


def report_dates(payload: dict[str, Any], as_of: date | None = None) -> list[date]:
    dates = [date.fromisoformat(line["date"]) for line in payload["postings"]]
    dates.extend(date.fromisoformat(row["data"]["date"][:10]) for row in payload["records"]
                 if row["type"] in ("bank_reconciliation", "goods_receipt", "inventory_transfer", "inventory_write_off") and not row["prototype"])
    dates.extend(date.fromisoformat(row["data"]["delivery_date"][:10]) for row in payload["records"]
                 if row["type"] == "delivery_note" and not row["prototype"])
    dates.extend(date.fromisoformat(row["data"]["date"][:10]) for row in payload["records"]
                 if row["type"] == "investment_market_price" and not row["prototype"])
    latest = max([as_of or datetime.now(ZoneInfo("America/Bogota")).date(), *dates])
    selected = {date(day.year, 12, 31) for day in dates if 1 < day.year < latest.year} | {latest}
    base_id = payload["base_currency"]["id"]
    for line in payload["postings"]:
        if line["transaction_currency_id"] and line["transaction_currency_id"] != base_id:
            day = date.fromisoformat(line["date"])
            if day.year > 1:
                selected.add(min(latest, date(day.year, day.month, monthrange(day.year, day.month)[1])))
    for row in payload["records"]:
        if row["type"] == "lock_date" and row["data"].get("lock_accounting_periods"):
            selected.add(date.fromisoformat(row["data"]["date"][:10]))
    return sorted(selected)


def number(cell: dict[str, Any]) -> Decimal:
    return Decimal(cell["value"] or 0)


def leaves(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    result = []
    for row in rows:
        if row["rows"]:
            result.extend(leaves(row["rows"]))
        elif row["key"] and row.get("cells"):
            result.append({"source_id": row["key"], "amount": str(number(row["cells"][0]))})
    return result


def read_reports(origin: str, cutoff: date) -> dict[str, Any]:
    end = cutoff.isoformat() + "T00:00:00"
    start = "0001-01-01T00:00:00"
    key = create(origin, "balance-sheet", title="ETL snapshot", periods=[{"date": end}])
    sheet = get(origin, "balance-sheet-view", key=key, language="en")
    groups = {row["key"]: number(row["cells"][0]) for row in sheet["rows"] if row["key"] and row["cells"]}
    key = create(
        origin,
        "profit-and-loss-statement",
        title="ETL snapshot",
        periods=[{"fromDate": start, "toDate": end}],
    )
    profit = get(origin, "profit-and-loss-statement-view", key=key, language="en")
    key = create(origin, "trial-balance", title="ETL snapshot", periods=[{"fromDate": start, "toDate": end}])
    trial = get(origin, "trial-balance-view", key=key, language="en")
    total_row = next(row for row in trial["rows"]["items"] if row["isTotalRow"])
    pnl = leaves(profit["rows"])
    return {
        "as_of": cutoff.isoformat(),
        "assets": str(groups.get(ASSETS, Decimal(0))),
        "liabilities": str(groups.get(LIABILITIES, Decimal(0))),
        "equity": str(groups.get(EQUITY, Decimal(0))),
        "net_income": str(sum((Decimal(row["amount"]) for row in pnl), Decimal(0))),
        "trial_debit": str(number(total_row["cells"][0])),
        "trial_credit": str(number(total_row["cells"][1])),
        "balance_accounts": leaves(sheet["rows"]),
        "profit_accounts": pnl,
    }


def document_views(origin: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    results = []
    for row in payload["records"]:
        if row["type"] not in DOCUMENTS or row["prototype"] or (row["type"] == "sales_order" and not row["data"].get("lines")):
            continue
        view = get(origin, row["type"].replace("_", "-") + "-view", key=row["id"], language="en")
        value = total(view)
        result = {"document_id": row["id"], "total": str(value)}
        if row["type"] in ("sales_invoice", "purchase_invoice"):
            due = next((cell for cell in view["table"]["totals"] if cell.get("label") == "Balance due"), None)
            if due is None:
                outstanding = value
            elif due.get("text"):
                presentation = due["text"]
                numeric = re.sub(r"[^0-9.\-]", "", presentation)
                outstanding = Decimal(numeric)
                if "(" in presentation:
                    outstanding = -abs(outstanding)
            else:
                outstanding = Decimal(due["number"] or 0)
            result["outstanding"] = str(outstanding)
        results.append(result)
    return results


def displayed_amount(value: str) -> Decimal:
    """Manager's English report cells render signed, grouped numeric text."""
    matching = re.search(r"[-(]?\s*\d[\d,]*(?:\.\d+)?\)?", value)
    if not matching:
        raise ValueError(f"Importe de informe no reconocido: {value!r}")
    numeric = matching.group().replace(" ", "").replace(",", "")
    return -Decimal(numeric[1:-1]) if numeric.startswith("(") else Decimal(numeric)


def treasury_views(origin: str, payload: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    transfers, reconciliations = [], []
    for row in payload["records"]:
        if row["prototype"] or row["type"] not in ("inter_account_transfer", "bank_reconciliation"):
            continue
        view = get(origin, row["type"].replace("_", "-") + "-view", key=row["id"], language="en")
        rows = view["table"]["rows"]
        if row["type"] == "inter_account_transfer":
            transfers.append({"document_id": row["id"],
                "sent_amount": str(displayed_amount(rows[0]["cells"][1]["text"])),
                "received_amount": str(Decimal(rows[1]["cells"][2]["value"]))})
            continue
        reported = {total["label"]: Decimal(total["number"]) for total in view["table"]["totals"]}
        deposits = withdrawals = Decimal(0)
        for line in rows[1:]:
            label, value = line["cells"]
            if label["text"].startswith("Pending deposit"):
                deposits += abs(displayed_amount(value["text"]))
            elif label["text"].startswith("Pending withdrawal"):
                withdrawals += abs(displayed_amount(value["text"]))
            else:
                raise ValueError("Fila de conciliación de Manager sin equivalencia.")
        statement = displayed_amount(rows[0]["cells"][1]["text"])
        difference = reported["Discrepancy"]
        reconciliations.append({"document_id": row["id"], "statement_balance": str(statement),
            "book_balance": str(reported["Closing balance as per balance sheet"]),
            "cleared_balance": str(statement - difference), "pending_deposits": str(deposits),
            "pending_withdrawals": str(withdrawals), "difference": str(difference)})
    return {"official_transfers": transfers, "official_bank_reconciliations": reconciliations}


def inventory_views(origin: str, payload: dict[str, Any], cutoff: date) -> dict[str, Any]:
    """Use the original reports independently of the decoder's transaction quantities."""
    end = cutoff.isoformat() + "T00:00:00"
    start = "0001-01-01T00:00:00"
    item_labels: dict[str, list[str]] = {}
    for row in payload["records"]:
        if row["type"] != "inventory_item" or row["prototype"]:
            continue
        data = row["data"]
        code, name = data.get("item_code") or "", data["item_name"]
        label = f"{code} - {name}" if code.strip() else name
        item_labels.setdefault(label, []).append(row["id"])

    def item_id(label: str) -> str:
        matches = item_labels.get(label, [])
        if len(matches) != 1:
            raise ValueError("Informe de inventario con identidad ambigua.")
        return matches[0]

    def rows(report: dict[str, Any]) -> list[dict[str, Any]]:
        return [row for row in report["rows"]["items"] if not row["isTotalRow"]]

    def period_report(kind: str) -> dict[str, Any]:
        key = create(origin, kind, fromDate=start, toDate=end)
        return get(origin, kind + "-view", key=key, language="en")

    owned = period_report("inventory-quantity-summary")
    valued = period_report("inventory-value-summary")
    quantities = [{"item_id": item_id(row["displayName"]), "quantity": str(number(row["cells"][-1]))}
                  for row in rows(owned)]
    values = [{"item_id": item_id(row["displayName"]), "value_base": str(number(row["cells"][-1]))}
              for row in rows(valued)]
    key = create(origin, "inventory-quantity-by-location", date=end)
    physical = get(origin, "inventory-quantity-by-location-view", key=key, language="en")
    physical_quantities = [{"item_id": item_id(row["displayName"]), "location_id": column["key"], "quantity": str(number(cell))}
                           for row in rows(physical) for column, cell in zip(physical["columns"][:-1], row["cells"][:-1], strict=True)
                           if number(cell)]
    return {"as_of": cutoff.isoformat(), "owned_quantities": quantities, "values": values, "physical_quantities": physical_quantities}


def project_views(origin: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    def account_leaves(rows: list[dict[str, Any]], sign: int = 1) -> list[dict[str, str]]:
        result = []
        for row in rows:
            factor = -sign if (row.get("name") or "").startswith("Less: ") else sign
            if row.get("rows"):
                result.extend(account_leaves(row["rows"], factor))
            elif row.get("key") and row.get("cells"):
                result.append({"source_id": row["key"], "amount": str(factor * number(row["cells"][0]))})
        return result

    result = []
    for row in payload["records"]:
        if row["type"] == "project" and not row["prototype"]:
            report = get(origin, "project-profit-and-loss-statement-view", key=row["id"], language="en")
            result.append({"project_id": row["id"], "accounts": account_leaves(report["rows"])})
    return result


def asset_views(origin: str, payload: dict[str, Any], cutoff: date) -> dict[str, Any]:
    result=[]
    for kind in ('fixed_asset','intangible_asset'):
        records=[row for row in payload['records'] if row['type']==kind and not row['prototype']]
        if not records:
            continue
        resource=kind.replace('_','-')+'-summary'
        key=create(origin,resource,fromDate='0001-01-01T00:00:00',toDate=cutoff.isoformat()+'T00:00:00')
        report=get(origin,resource+'-view',key=key,language='en')
        rows={row['displayName']:row for row in report['rows']['items'] if not row.get('isTotalRow')}
        for record in records:
            data=record['data']
            name=(data.get('item_code')+' - ' if data.get('item_code') else '')+data['item_name']
            group=rows.get(name)
            cost=Decimal(0)
            accumulated=Decimal(0)
            if group:
                for child in group['rows']['items']:
                    if child['displayName']=='At cost':
                        cost=number(child['cells'][-1])
                    else:
                        accumulated=-number(child['cells'][-1])
            result.append({'asset_id':record['id'],'kind':kind,'cost_base':str(cost),'accumulated_base':str(accumulated),'carrying_base':str(cost-accumulated)})
    return {'as_of':cutoff.isoformat(),'assets':result}


def payroll_views(origin: str, payload: dict[str, Any], cutoff: date) -> dict[str, Any]:
    records = [row for row in payload["records"] if row["type"] in ("employee","expense_claims_payer") and not row["prototype"]]
    result = []
    for kind, resource in [("employee","payslip-summary"),("expense_claims_payer","expense-claims-summary")]:
        parties = [record for record in records if record["type"]==kind]
        if not parties:
            continue
        key = create(origin,resource,fromDate="0001-01-01T00:00:00",toDate=cutoff.isoformat()+"T00:00:00")
        report = get(origin,resource+"-view",key=key,language="en")
        rows = [row for row in report["rows"]["items"] if not row.get("isTotalRow")]
        for record in parties:
            data = record["data"]
            name = ((data.get("code")+" - ") if kind=="employee" and data.get("code") else "")+data["name"]
            matching = [row for row in rows if row.get("displayName")==name]
            if len(matching)>1:
                raise RuntimeError("Informe de nómina con nombres ambiguos: "+name)
            if kind=="employee":
                values = [str(number(cell)) for cell in matching[0]["cells"]] if matching else ["0"]*4
                result.append({"kind":kind,"party_id":record["id"],**dict(zip(("earnings","deductions","net_amount","contributions"),values,strict=True))})
            else:
                value = str(number(matching[0]["cells"][-1])) if matching else "0"
                result.append({"kind":kind,"party_id":record["id"],"outstanding_base":value})
    return {"as_of":cutoff.isoformat(),"parties":result}


def collect(
    database: Path, manager_dll: Path, payload: dict[str, Any], as_of: date | None = None
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="manager-reference-") as directory:
        root = Path(directory)
        businesses = root / "Businesses"
        businesses.mkdir()
        shutil.copyfile(database, businesses / (BUSINESS + ".manager"))
        origin = f"http://127.0.0.1:{free_port()}"
        with (root / "manager.log").open("w") as log:
            server = subprocess.Popen(
                ["dotnet", str(manager_dll), "--urls", origin, "--path", directory, "--edition=desktop"],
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
                            raise RuntimeError("ManagerServer terminó durante la restauración.")
                        time.sleep(0.2)
                else:
                    raise RuntimeError("ManagerServer no inició la restauración.")
                dates = report_dates(payload, as_of)
                result = {
                    "official_reports": [read_reports(origin, cutoff) for cutoff in dates],
                    "official_documents": document_views(origin, payload),
                    **treasury_views(origin, payload),
                    "source_as_of": dates[-1].isoformat(),
                }
                if any(row["type"] == "project" and not row["prototype"] for row in payload["records"]):
                    result["official_projects"] = project_views(origin, payload)
                if any(row["type"] in ("fixed_asset","intangible_asset") and not row["prototype"] for row in payload["records"]):
                    result["official_assets"] = [asset_views(origin,payload,cutoff) for cutoff in dates]
                if any(row["type"] in ("employee","expense_claims_payer") and not row["prototype"] for row in payload["records"]):
                    result["official_payroll"] = [payroll_views(origin,payload,cutoff) for cutoff in dates]
                if any(row["type"] == "inventory_item" and not row["prototype"] for row in payload["records"]):
                    result["official_inventory"] = [inventory_views(origin, payload, cutoff) for cutoff in dates]
                return result
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
