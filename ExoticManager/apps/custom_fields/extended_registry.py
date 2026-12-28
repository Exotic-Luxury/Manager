from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.apps import apps
from django.http import Http404

from apps.businesses.models import Business


@dataclass(frozen=True)
class Target:
    model: str
    module: str
    parent_field: str = ""

    def resolve(self, business: Business, key: UUID, *, lock: bool = False) -> Any:
        query = apps.get_model(self.model)._default_manager.filter(business=business, pk=key)
        if lock:
            query = query.select_for_update()
        entity = query.first()
        if entity is None:
            raise Http404
        return entity


EXTENDED_TARGETS = {
    "projects": Target("projects.Project", "projects"),
    "bank_and_cash_accounts": Target("bank_and_cash_accounts.BankAccount", "bank_and_cash_accounts"),
    "divisions": Target("divisions.Division", "divisions"),
    "inventory_locations": Target("inventory_locations.InventoryLocation", "inventory_locations"),
    "sales_quotes": Target("sales_quotes.SalesQuote", "sales_quotes"),
    "purchase_quotes": Target("purchase_quotes.PurchaseQuote", "purchase_quotes"),
    "sales_orders": Target("sales_orders.SalesOrder", "sales_orders"),
    "purchase_orders": Target("purchase_orders.PurchaseOrder", "purchase_orders"),
    "sales_invoices": Target("sales_invoices.SalesInvoice", "sales_invoices"),
    "purchase_invoices": Target("purchase_invoices.PurchaseInvoice", "purchase_invoices"),
    "credit_notes": Target("credit_notes.CreditNote", "credit_notes"),
    "debit_notes": Target("debit_notes.DebitNote", "debit_notes"),
    "receipts": Target("receipts.Receipt", "receipts"),
    "payments": Target("payments.Payment", "payments"),
    "goods_receipts": Target("goods_receipts.GoodsReceipt", "goods_receipts"),
    "delivery_notes": Target("delivery_notes.DeliveryNote", "delivery_notes"),
    "inventory_transfers": Target("inventory_transfers.InventoryTransfer", "inventory_transfers"),
    "inventory_write_offs": Target("inventory_write_offs.InventoryWriteOff", "inventory_write_offs"),
    "inter_account_transfers": Target(
        "inter_account_transfers.InterAccountTransfer", "inter_account_transfers"
    ),
    "bank_reconciliations": Target("bank_reconciliations.BankReconciliation", "bank_reconciliations"),
    "journal_entries": Target("journal_entries.JournalEntry", "journal_entries"),
    "employees": Target("employees.Employee", "employees"),
    "fixed_assets": Target("fixed_assets.FixedAsset", "fixed_assets"),
    "intangible_assets": Target("intangible_assets.IntangibleAsset", "intangible_assets"),
    "investments": Target("investments.Investment", "investments"),
    "capital_accounts": Target("capital_accounts.CapitalAccount", "capital_accounts"),
    "special_accounts": Target("special_accounts.SpecialAccount", "special_accounts"),
    "inventory_kits": Target("inventory_kits.InventoryKit", "inventory_kits"),
    "production_orders": Target("production_orders.ProductionOrder", "production_orders"),
    "payslips": Target("payslips.Payslip", "payslips"),
    "expense_claims": Target("expense_claims.ExpenseClaim", "expense_claims"),
    "depreciation_entries": Target("depreciation_entries.DepreciationEntry", "depreciation_entries"),
    "amortization_entries": Target("amortization_entries.AmortizationEntry", "amortization_entries"),
    "billable_time": Target("billable_time.BillableTimeEntry", "billable_time"),
    "withholding_tax_receipts": Target("withholding_tax_receipts.WithholdingTaxReceipt", "withholding_tax_receipts"),
    "folders": Target("folders.Folder", "folders"),
    "expense_claim_lines": Target("expense_claims.ExpenseClaimLine", "expense_claims", "document"),
    "depreciation_lines": Target("depreciation_entries.DepreciationLine", "depreciation_entries", "document"),
    "amortization_lines": Target("amortization_entries.AmortizationLine", "amortization_entries", "document"),
}
for resource, target in tuple(EXTENDED_TARGETS.items()):
    if resource in {
        "sales_quotes",
        "purchase_quotes",
        "sales_orders",
        "purchase_orders",
        "sales_invoices",
        "purchase_invoices",
        "credit_notes",
        "debit_notes",
        "receipts",
        "payments",
        "goods_receipts",
        "delivery_notes",
        "inventory_transfers",
        "inventory_write_offs",
        "journal_entries",
    }:
        EXTENDED_TARGETS[
            resource.removesuffix("s") + "_lines" if resource != "journal_entries" else "journal_entry_lines"
        ] = Target(
            target.model + "Line", resource, "journal_entry" if resource == "journal_entries" else "document"
        )

MODEL_RESOURCES = {target.model.lower(): resource for resource, target in EXTENDED_TARGETS.items()}
