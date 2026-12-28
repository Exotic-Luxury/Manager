"""Compare persisted postings and portfolio to the independent ManagerServer calculations."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from django.apps import apps

from apps.attachments.models import Attachment, StoredFile
from apps.audit.models import AuditEntry
from apps.bank_reconciliations.models import BankReconciliation
from apps.bank_reconciliations.services import totals as bank_totals
from apps.emails.models import EmailMessage
from apps.inter_account_transfers.models import InterAccountTransfer
from apps.investments.models import Investment
from apps.ledger.models import Posting, PostingLine
from apps.legacy_import.catalogs import day
from apps.legacy_import.dataset import amount, sha
from apps.legacy_import.documents import CASH, COMMERCIAL, NOTES, STOCK, DocumentLoader
from apps.legacy_import.inventory import reconcile_inventory
from apps.legacy_import.models import ImportRun
from apps.legacy_import.subledgers import historical_valuations
from apps.projects.models import Project
from apps.projects.services import project_performance
from apps.reports import selectors

ZERO = Decimal(0)


def verify_official_reports(
    loader: DocumentLoader,
    cutoff: date,
    balance: dict[str, Any],
    profit: dict[str, Any],
    portfolio: dict[str, Decimal],
    differences: list[dict[str, Any]],
) -> bool:
    reference = next(
        (r for r in loader.source.get("official_reports", []) if r["as_of"] == cutoff.isoformat()), None
    )
    if reference is None:
        return False
    for field in ("assets", "liabilities", "equity"):
        if amount(reference[field]) != amount(balance["totals"][field]):
            differences.append(
                {
                    "code": "manager_report_difference",
                    "field": field,
                    "manager": reference[field],
                    "exoticmanager": balance["totals"][field],
                }
            )
    if amount(reference["net_income"]) != amount(profit["totals"]["net_income"]):
        differences.append(
            {
                "code": "manager_report_difference",
                "field": "net_income",
                "manager": reference["net_income"],
                "exoticmanager": profit["totals"]["net_income"],
            }
        )
    if amount(reference["trial_debit"]) != amount(reference["trial_credit"]):
        differences.append({"code": "manager_trial_unbalanced"})
    totals = {
        str(row.id): row for row in selectors.account_totals(loader.business, selectors.Period(None, cutoff))
    }
    source_balance: dict[str, Decimal] = defaultdict(Decimal)
    source_profit: dict[str, Decimal] = defaultdict(Decimal)
    for source_id, account in loader.accounts.items():
        row = totals[str(account.pk)]
        if row.kind in ("income", "expense"):
            source_profit[source_id] = -row.closing
        else:
            source_balance[source_id] = row.closing if row.kind == "asset" else -row.closing
        if loader.account_info[source_id]["type"] == "balance_sheet_retained_earnings_account":
            source_balance[source_id] += amount(profit["totals"]["net_income"])
    default_control = next(
        key
        for key, record in loader.account_info.items()
        if record["type"] == "balance_sheet_cash_at_bank_account"
    )
    for source_id, bank in loader.banks.items():
        control = loader.rows[source_id].payload["data"].get("control_account") or default_control
        source_balance[control] += totals[str(bank.account_id)].closing
    # Manager reports cost and market adjustments together. The destination keeps separate accounts.
    valuation_accounts = {
        str(cost): str(valuation)
        for cost, valuation in Investment.objects.filter(business=loader.business).values_list(
            "cost_account_id", "valuation_account_id"
        )
    }
    for source_id, account in loader.accounts.items():
        if valuation := valuation_accounts.get(str(account.pk)):
            source_balance[source_id] += totals[valuation].closing
    for key, target in (("balance_accounts", source_balance), ("profit_accounts", source_profit)):
        original = {row["source_id"]: amount(row["amount"]) for row in reference[key]}
        for source_id in set(original) | set(target):
            if original.get(source_id, ZERO) != target.get(source_id, ZERO):
                differences.append(
                    {
                        "code": "manager_report_account_difference",
                        "source_id": source_id,
                        "manager": str(original.get(source_id, ZERO)),
                        "exoticmanager": str(target.get(source_id, ZERO)),
                    }
                )
    if cutoff.isoformat() == loader.source.get("source_as_of"):
        for view in loader.source.get("official_documents", []):
            record = loader.rows[view["document_id"]]
            if not record.destination_id:
                differences.append({"code": "manager_document_missing", "source_id": view["document_id"]})
                continue
            model = apps.get_model(record.destination_model)
            target_document = model._default_manager.get(pk=record.destination_id, business=loader.business)
            if amount(view["total"]) != target_document.total or (
                "outstanding" in view
                and amount(view["outstanding"]) != portfolio.get(str(target_document.pk), ZERO)
            ):
                differences.append(
                    {"code": "manager_document_view_difference", "source_id": view["document_id"]}
                )
        verify_treasury_views(loader, differences)
    return True


def verify_treasury_views(loader: DocumentLoader, differences: list[dict[str, Any]]) -> None:
    for view in loader.source.get("official_transfers", []):
        record = loader.rows[view["document_id"]]
        transfer = (
            InterAccountTransfer.objects.filter(business=loader.business, pk=record.destination_id).first()
            if record.destination_id
            else None
        )
        data = loader.data(record)
        if (
            transfer is None
            or transfer.reference != (data.get("reference") or "")
            or transfer.document_date != day(data["date"])
            or transfer.from_bank_id != loader.banks[data["paid_from"]].pk
            or transfer.to_bank_id != loader.banks[data["received_in"]].pk
            or transfer.sent_amount != amount(view["sent_amount"])
            or transfer.received_amount != amount(view["received_amount"])
        ):
            differences.append({"code": "manager_transfer_difference", "source_id": view["document_id"]})
    for view in loader.source.get("official_bank_reconciliations", []):
        record = loader.rows[view["document_id"]]
        target = (
            BankReconciliation.objects.filter(business=loader.business, pk=record.destination_id).first()
            if record.destination_id
            else None
        )
        data = loader.data(record)
        if (
            target is None
            or target.status != "posted"
            or target.bank_account_id != loader.banks[data["bank_account"]].pk
            or target.statement_date != day(data["date"])
            or target.statement_balance != amount(view["statement_balance"])
        ):
            differences.append(
                {"code": "manager_bank_reconciliation_missing", "source_id": view["document_id"]}
            )
            continue
        result = bank_totals(target)
        if any(
            getattr(result, field) != amount(view[field])
            for field in (
                "book_balance",
                "cleared_balance",
                "pending_deposits",
                "pending_withdrawals",
                "difference",
            )
        ):
            differences.append(
                {"code": "manager_bank_reconciliation_difference", "source_id": view["document_id"]}
            )


def verify_project_views(loader: DocumentLoader, cutoff: date, differences: list[dict[str, Any]]) -> bool:
    if cutoff.isoformat() != loader.source.get("source_as_of") or not loader.source.get("official_projects"):
        return False
    account_ids = {str(account.pk): key for key, account in loader.accounts.items()}
    for reference in loader.source.get("official_projects", []):
        project = loader.ref(reference["project_id"], Project)
        assert project is not None
        performance = project_performance(project, None, cutoff)
        expected = {row["source_id"]: amount(row["amount"]) for row in reference["accounts"]}
        actual = {
            account_ids[row.account_id]: row.amount_base if row.kind == "income" else -row.amount_base
            for row in performance.accounts
        }
        for key in expected.keys() | actual.keys():
            if expected.get(key, ZERO) != actual.get(key, ZERO):
                differences.append(
                    {
                        "code": "manager_project_account_difference",
                        "project_id": reference["project_id"],
                        "source_id": key,
                        "manager": str(expected.get(key, ZERO)),
                        "exoticmanager": str(actual.get(key, ZERO)),
                    }
                )
    return True


def verify_asset_views(loader: DocumentLoader, cutoff: date, differences: list[dict[str, Any]]) -> bool:
    from apps.legacy_import.assets import ASSET_TYPES
    from apps.specialized.asset_services import balances

    views = [
        report for report in loader.source.get("official_assets", []) if report["as_of"] == cutoff.isoformat()
    ]
    if not views:
        return False
    for reference in views[0]["assets"]:
        asset = loader.ref(reference["asset_id"], ASSET_TYPES[reference["kind"]])
        if asset is None:
            differences.append({"code": "manager_asset_missing", "source_id": reference["asset_id"]})
            continue
        actual = balances(asset, cutoff)
        for field in ("cost_base", "accumulated_base", "carrying_base"):
            if actual[field] != amount(reference[field]):
                differences.append(
                    {
                        "code": "manager_asset_value_difference",
                        "source_id": reference["asset_id"],
                        "field": field,
                        "manager": reference[field],
                        "exotic_manager": str(actual[field]),
                    }
                )
    return True


def verify_payroll(loader: DocumentLoader, cutoff: date, differences: list[dict[str, Any]]) -> bool:
    from django.db.models import Sum

    from apps.employees.models import Employee
    from apps.expense_claims.models import ExpenseClaimsPayer
    from apps.payslips.models import Payslip
    from apps.specialized.party_services import party_balance

    records = loader.of_type("employee","expense_claims_payer")
    if not records:
        return False
    reference = next((row for row in loader.source.get("official_payroll",[]) if row["as_of"]==cutoff.isoformat()),None)
    if reference is None:
        differences.append({"code":"manager_payroll_report_missing","as_of":cutoff.isoformat()})
        return False
    official = {row["party_id"]:row for row in reference["parties"]}
    for record in records:
        key = str(record.source_object_id)
        model = Employee if record.source_type=="employee" else ExpenseClaimsPayer
        party = loader.ref(key,model)
        if party is None or key not in official:
            differences.append({"code":"manager_payroll_party_missing","party_id":key})
            continue
        balance = party_balance(party,cutoff)
        kind = "employee" if model is Employee else "expense_claim_payer"
        source_lines = [line for line in loader.source["postings"] if not line["cash_basis_adjustment"] and day(line["date"])<=cutoff and line.get(kind+"_id")==key and loader.source_account(line).pk==party.control_account_id]
        source_balance = sum((-amount(line["base_amount"]) for line in source_lines), ZERO)
        source_native = sum((-amount(line["account_amount"]) for line in source_lines), ZERO)
        if balance["outstanding_base"] != source_balance:
            differences.append({"code":"payroll_control_balance_difference","party_id":key,"manager":str(source_balance),"exoticmanager":str(balance["outstanding_base"])})
        if balance["outstanding"] != source_native:
            differences.append({"code":"payroll_native_balance_difference","party_id":key,"manager":str(source_native),"exoticmanager":str(balance["outstanding"])})
        if model is ExpenseClaimsPayer:
            actual={"outstanding_base":balance["outstanding_base"]}
        else:
            actual=Payslip.objects.filter(business=loader.business,employee_id=party.pk,status="posted",document_date__lte=cutoff).aggregate(earnings=Sum("earnings",default=ZERO),deductions=Sum("deductions",default=ZERO),net_amount=Sum("net_amount",default=ZERO),contributions=Sum("contributions",default=ZERO))
        for field,value in actual.items():
            if amount(official[key][field])!=value:
                differences.append({"code":"manager_payroll_report_difference","party_id":key,"field":field,"manager":official[key][field],"exoticmanager":str(value)})
    return True


def reconcile(run: ImportRun, cutoff: date) -> dict[str, Any]:
    business = run.business
    loader = DocumentLoader(run, run.actor)
    differences: list[dict[str, Any]] = []
    # Compare each side independently, including division, document and posting date.
    expected: dict[tuple[str, ...], Decimal] = defaultdict(Decimal)
    actual: dict[tuple[str, ...], Decimal] = defaultdict(Decimal)
    key: tuple[str, ...]
    source_documents = {row["id"]: row for row in run.manifest["documents"]}
    source_portfolio: dict[str, Decimal] = defaultdict(Decimal)
    source_bank: dict[str, Decimal] = defaultdict(Decimal)
    source_bank_currency: dict[str, Decimal] = defaultdict(Decimal)
    source_portfolio_base: dict[str, Decimal] = defaultdict(Decimal)
    for line in run.manifest["postings"]:
        source_id = line["document_id"]
        if (
            not source_documents[source_id]["is_general_ledger"]
            or line["cash_basis_adjustment"]
            or day(line["date"]) > cutoff
        ):
            continue
        value = amount(line["base_amount"])
        if not value:
            continue
        mapping = loader.rows[source_id]
        if not mapping.destination_id:
            differences.append({"code": "unmapped_posting", "source_id": source_id})
            continue
        account = loader.source_account(line)
        from apps.divisions.models import Division

        division = loader.ref(line["division_id"], Division)
        project = loader.ref(line.get("project_id"), Project)
        from apps.legacy_import.assets import disposal_id
        destination = disposal_id(mapping.destination_id) if line.get("fixed_asset_disposal") or line.get("intangible_asset_disposal") else mapping.destination_id
        key = (
            str(destination),
            line["date"],
            str(account.pk),
            str(division.pk) if division else "",
            str(project.pk) if project else "",
            "debit" if value > 0 else "credit",
        )
        expected[key] += abs(value)
        if account.role == "receivable" and line["sales_invoice_id"]:
            source_portfolio[line["sales_invoice_id"]] += amount(line["account_amount"])
            source_portfolio_base[line["sales_invoice_id"]] += value
        elif account.role == "payable" and line["purchase_invoice_id"]:
            source_portfolio[line["purchase_invoice_id"]] -= amount(line["account_amount"])
            source_portfolio_base[line["purchase_invoice_id"]] -= value
        if account.role == "bank_cash":
            source_bank[str(account.pk)] += value
            source_bank_currency[str(account.pk)] += amount(line["account_amount"])
    for mark, investment, destination, delta in historical_valuations(loader):
        if day(mark["date"]) > cutoff or not delta:
            continue
        for mark_account_id, value in ((investment.valuation_account_id, delta), (investment.unrealized_account_id, -delta)):
            key = (
                str(destination), mark["date"], str(mark_account_id),
                str(investment.division_id) if investment.division_id else "", "",
                "debit" if value > 0 else "credit",
            )
            expected[key] += abs(value)
    from apps.billable_time.models import BillableTimeSettlement
    settlement_ids={str(row["id"]):str(row["entry_id"]) for row in BillableTimeSettlement.objects.filter(business=business).values("id","entry_id")}
    lines = PostingLine.objects.filter(
        business=business, posting__is_finalized=True, posting__effective_date__lte=cutoff
    ).select_related("posting__source")
    for line in lines:
        key = (
            settlement_ids.get(str(line.posting.source.document_id),str(line.posting.source.document_id)),
            line.posting.effective_date.isoformat(),
            str(line.account_id),
            str(line.division_id) if line.division_id else "",
            str(line.project_id) if line.project_id else "",
            "debit" if line.debit_base else "credit",
        )
        actual[key] += line.debit_base or line.credit_base
    # Manager records the invoice control gross and separately credits withholding.
    # The destination records a single net control line, preserving the same balance.
    for row in loader.of_type("sales_invoice","purchase_invoice"):
        data=loader.data(row)
        if not data.get("withholding_tax") or not row.destination_id:
            continue
        for prefix in {key[:-1] for key in expected if key[0]==str(row.destination_id)}:
            control=next((account for account in loader.accounts.values() if str(account.pk)==prefix[2]),None)
            if control is None or control.role not in ("receivable","payable"):
                continue
            for values in (expected,actual):
                debit_key=(*prefix,"debit")
                credit_key=(*prefix,"credit")
                net=values.get(debit_key,ZERO)-values.get(credit_key,ZERO)
                values[debit_key]=max(net,ZERO)
                values[credit_key]=max(-net,ZERO)
    for key in sorted(expected.keys() | actual.keys()):
        if expected[key] != actual[key]:
            differences.append(
                {
                    "code": "posting_difference",
                    "document_id": key[0],
                    "date": key[1],
                    "account_id": key[2],
                    "division_id": key[3],
                    "project_id": key[4],
                    "side": key[5],
                    "manager": str(expected[key]),
                    "exoticmanager": str(actual[key]),
                }
            )
    resources = {
        "sales_invoices",
        "purchase_invoices",
        "receipts",
        "payments",
        "credit_notes",
        "debit_notes",
        "ledger",
    }
    ar = selectors.portfolio(business, "receivable", cutoff, visible_resources=resources)
    ap = selectors.portfolio(business, "payable", cutoff, visible_resources=resources)
    portfolio = {
        str(row["id"]): amount(row["outstanding"])
        for report in (ar, ap)
        for row in report["rows"]
        if row["row_type"] == "invoice"
    }
    portfolio_base = {
        str(row["id"]): amount(row["outstanding_base"])
        for report in (ar, ap)
        for row in report["rows"]
        if row["row_type"] == "invoice"
    }
    for row in loader.of_type("sales_invoice", "purchase_invoice"):
        source_id = str(row.source_object_id)
        if source_portfolio[source_id] != portfolio.get(
            str(row.destination_id), ZERO
        ) or source_portfolio_base[source_id] != portfolio_base.get(str(row.destination_id), ZERO):
            differences.append(
                {
                    "code": "outstanding_difference",
                    "source_id": source_id,
                    "manager": str(source_portfolio[source_id]),
                    "exoticmanager": str(portfolio.get(str(row.destination_id), ZERO)),
                }
            )
    # This covers periods with no movements too, and validates the report read models.
    period = selectors.Period(None, cutoff)
    trial = selectors.trial_balance(business, period)
    balance = selectors.balance_sheet(business, period, None)
    profit = selectors.profit_and_loss(business, period, None)
    banks = selectors.bank_balances(business, period)
    if not all((trial["balanced"], balance["balanced"], ar["reconciled"], ap["reconciled"])):
        differences.append({"code": "reports_unbalanced"})
    if amount(banks["closing_base"]) != sum(source_bank.values(), ZERO):
        differences.append({"code": "bank_difference"})
    for bank in banks["accounts"]:
        account_id = str(bank["account_id"])
        if (
            amount(bank["closing_base"]) != source_bank[account_id]
            or amount(bank["closing"]) != source_bank_currency[account_id]
        ):
            differences.append({"code": "bank_account_difference", "account_id": account_id})
    if amount(balance["totals"]["accumulated_result"]) != amount(profit["totals"]["net_income"]):
        differences.append({"code": "income_difference"})
    for row in run.object_maps.all():
        if row.status == "loaded":
            model = apps.get_model(row.destination_model)
            target = model._default_manager.filter(pk=row.destination_id, business=business).first()
            if target is None:
                differences.append({"code": "missing_destination", "source_id": str(row.source_object_id)})
                continue
            data = row.payload["data"]
            source_type = row.source_type
            source_id = str(row.source_object_id)
            if source_type in COMMERCIAL or source_type in CASH:
                if source_type == "sales_order" and not data.get("lines") and not target.document_date:
                    if target.reference != (data.get("reference") or "") or target.lines.exists():
                        differences.append({"code": "document_fields_difference", "source_id": source_id})
                    continue
                expected_total=amount(source_documents[source_id]["total"])
                if data.get("withholding_tax") and source_type in COMMERCIAL and not COMMERCIAL[source_type].order:
                    expected_total-=target.withholding_total
                if (
                    target.reference != (data.get("reference") or "")
                    or target.document_date != day(data.get("issue_date") or data["date"])
                    or target.total != expected_total
                ):
                    differences.append({"code": "document_fields_difference", "source_id": source_id})
                if source_type in COMMERCIAL:
                    reference = source_documents[source_id]
                    if not COMMERCIAL[source_type].order and target.due_date != day(reference["due_date"]):
                        differences.append({"code": "due_date_difference", "source_id": source_id})
                    expected_count = 0
                    for line in data.get("lines") or []:
                        expected_count += 1
                        item = loader.rows.get(line.get("item"))
                        if item is not None and item.source_type == "inventory_kit":
                            recipe = loader.data(item).get("bill_of_materials") or []
                            expected_count += len({part["inventory_item"] for part in recipe})
                    actual_count = len(target.regular_lines) if source_type == "purchase_invoice" else target.lines.count()
                    if actual_count != expected_count:
                        differences.append({"code": "document_line_count_difference", "source_id": source_id})
                    source_tax = sum(
                        (
                            amount(line["transaction_amount"])
                            for line in loader.lines[source_id]
                            if line["is_tax"] and line["tax_code_id"]
                        ),
                        ZERO,
                    )
                    if target.tax_total != (-source_tax if COMMERCIAL[source_type].sale else source_tax):
                        differences.append({"code": "tax_difference", "source_id": source_id})
            if source_type in ("goods_receipt", "delivery_note"):
                field = "purchase_invoice" if source_type == "goods_receipt" else "sales_invoice"
                if data.get(field):
                    invoice = loader.rows.get(data[field])
                    if not invoice or not target.manual_invoice_links.filter(invoice_id=invoice.destination_id, is_active=True).exists():
                        differences.append({"code": "stock_invoice_link_difference", "source_id": source_id})
            if source_type in NOTES:
                spec = NOTES[source_type]
                original_invoice = data.get("sales_invoice" if spec.sale else "purchase_invoice")
                linked = loader.rows[original_invoice].destination_id if original_invoice else None
                if (
                    target.reference != (data.get("reference") or "")
                    or target.document_date != day(data["issue_date"])
                    or target.invoice_id != linked
                    or target.total != amount(source_documents[source_id]["total"])-(target.withholding_total if data.get("withholding_tax") else ZERO)
                    or target.lines.count() != len(data.get("lines") or [])
                ):
                    differences.append({"code": "note_fields_difference", "source_id": source_id})
            if source_type in STOCK:
                if (
                    target.reference != (data.get("reference") or "")
                    or target.document_date != day(data.get("delivery_date") or data["date"])
                    or target.status != "posted"
                    or target.lines.count()
                    != len(data.get("items" if source_type == "inventory_write_off" else "lines") or [])
                ):
                    differences.append(
                        {"code": "inventory_document_fields_difference", "source_id": source_id}
                    )
            if source_type == "inventory_unit_cost":
                if target.effective_date != day(data["date"]) or target.unit_cost_base != amount(
                    data["unit_cost"]
                ):
                    differences.append({"code": "inventory_unit_cost_difference", "source_id": source_id})
            if source_type in ("customer", "supplier", "non_inventory_item", "inventory_item"):
                field = "item_code" if source_type == "inventory_item" else "code"
                if getattr(target, field) != (data.get(field) or ""):
                    differences.append({"code": "identifier_difference", "source_id": source_id})
        elif row.status != "archived":
            differences.append({"code": "unmapped_record", "source_id": str(row.source_object_id)})
    official_verified = verify_official_reports(loader, cutoff, balance, profit, portfolio, differences)
    inventory_verified = reconcile_inventory(loader, cutoff, differences)
    projects_verified = verify_project_views(loader, cutoff, differences)
    assets_verified = verify_asset_views(loader, cutoff, differences)
    payroll_verified = verify_payroll(loader, cutoff, differences)
    from apps.legacy_import.subledgers import verify_subledgers
    subledgers_verified = verify_subledgers(loader,cutoff,differences)
    expected_email = {r["id"] for r in run.manifest["emails"]}
    actual_email = {
        str(key)
        for key in EmailMessage.objects.filter(business=business, legacy_id__isnull=False).values_list(
            "legacy_id", flat=True
        )
    }
    if expected_email != actual_email:
        differences.append({"code": "email_inventory_difference"})
    changes = {r["id"] for r in run.manifest["changes"]}
    persisted_changes = {
        str(key)
        for key in AuditEntry.objects.filter(business=business, legacy_change_id__isnull=False).values_list(
            "legacy_change_id", flat=True
        )
    }
    if changes != persisted_changes:
        differences.append({"code": "audit_inventory_difference"})
    expected_files = {r["sha256"]: r["size"] for r in run.manifest["files"]}
    from django.db.models import Exists, OuterRef

    file_links = Attachment.objects.filter(file_id=OuterRef("pk"))
    legacy_files = StoredFile.objects.filter(business=business).filter(
        Exists(file_links.exclude(kind="upload")) | ~Exists(file_links)
    )
    actual_files = {row.sha256: row.size for row in legacy_files}
    if expected_files != actual_files:
        differences.append({"code": "file_inventory_difference"})
    for file in legacy_files:
        if len(file.content) != file.size or sha(bytes(file.content)) != file.sha256:
            differences.append({"code": "file_hash_difference", "sha256": file.sha256})
    expected_attachments = len(run.manifest["media"]) + len(loader.of_type("attachment"))
    actual_attachments = Attachment.objects.filter(business=business).exclude(kind="upload").count()
    if expected_attachments != actual_attachments:
        differences.append({"code": "attachment_inventory_difference"})
    postings_count = Posting.objects.filter(
        business=business, effective_date__lte=cutoff, is_finalized=True
    ).count()
    trial_debit = sum((v for k, v in actual.items() if k[-1] == "debit"), ZERO)
    trial_credit = sum((v for k, v in actual.items() if k[-1] == "credit"), ZERO)
    if trial_debit != trial_credit:
        differences.append({"code": "ledger_unbalanced"})
    return {
        "as_of": cutoff.isoformat(),
        "matches": not differences,
        "official_reports_verified": official_verified,
        "official_inventory_verified": inventory_verified,
        "official_projects_verified": projects_verified,
        "official_assets_verified": assets_verified,
        "official_payroll_verified": payroll_verified,
        "specialized_subledgers_verified": subledgers_verified,
        "differences": differences,
        "posting_count": postings_count,
        "movement_groups": len(expected),
        "total_debit": str(trial_debit),
        "total_credit": str(trial_credit),
        "balance_sheet": balance["totals"],
        "profit_and_loss": profit["totals"],
        "bank_balance": banks["closing_base"],
        "receivable": ar["net_base"],
        "payable": ap["net_base"],
        "source_objects": run.object_maps.count(),
        "history_changes": len(changes),
        "emails": len(expected_email),
        "attachments": actual_attachments,
        "files": len(actual_files),
    }
