"""Domain registration of specialized accounting sources and dimensions."""

SOURCES: dict[str, tuple[str, str]] = {
    "fixed_asset_acquisition": ("fixed_assets", "fixed_assets.AssetAcquisition"),
    "fixed_asset_disposal": ("fixed_assets", "fixed_assets.AssetDisposal"),
    "depreciation_entry": ("depreciation_entries", "depreciation_entries.DepreciationEntry"),
    "intangible_asset_acquisition": ("intangible_assets", "intangible_assets.IntangibleAcquisition"),
    "intangible_asset_disposal": ("intangible_assets", "intangible_assets.IntangibleDisposal"),
    "amortization_entry": ("amortization_entries", "amortization_entries.AmortizationEntry"),
    "investment_transaction": ("investments", "investments.InvestmentTransaction"),
    "investment_valuation": ("investments", "investments.InvestmentValuation"),
    "employee_settlement": ("employees", "employees.EmployeePayment"),
    "expense_claim_reimbursement": ("expense_claims", "expense_claims.ClaimReimbursement"),
    "payslip": ("payslips", "payslips.Payslip"),
    "expense_claim": ("expense_claims", "expense_claims.ExpenseClaim"),
    "late_payment_fee": ("late_payment_fees", "late_payment_fees.LatePaymentFee"),
    "billable_time_settlement": ("billable_time", "billable_time.BillableTimeSettlement"),
    "billable_time": ("billable_time", "billable_time.BillableTimeEntry"),
    "withholding_tax_receipt": ("withholding_tax_receipts", "withholding_tax_receipts.WithholdingTaxReceipt"),
    "capital_transaction": ("capital_accounts", "capital_accounts.CapitalTransaction"),
    "special_account_transaction": ("special_accounts", "special_accounts.SpecialAccountTransaction"),
    "production_order": ("production_orders", "production_orders.ProductionOrder"),
}
DIMENSIONS = {
    "fixed_asset": "fixed_assets.FixedAsset",
    "intangible_asset": "intangible_assets.IntangibleAsset",
    "investment": "investments.Investment",
    "employee": "employees.Employee",
    "capital_account": "capital_accounts.CapitalAccount",
    "special_account": "special_accounts.SpecialAccount",
    "expense_claim_payer": "expense_claims.ExpenseClaimsPayer",
}
