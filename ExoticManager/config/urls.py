from django.contrib import admin
from django.urls import URLPattern, URLResolver, include, path, re_path
from drf_spectacular.views import SpectacularYAMLAPIView
from rest_framework.authentication import SessionAuthentication
from rest_framework.routers import DefaultRouter

from apps.amortization_entries.api import AmortizationEntryViewSet
from apps.attachments.api import AttachmentViewSet
from apps.audit.api import AuditViewSet
from apps.backups.api import BackupViewSet, RestoreViewSet
from apps.bank_and_cash_accounts.api import BankAccountViewSet
from apps.bank_reconciliations.api import ReconciliationViewSet
from apps.bank_rules.api import BankRuleViewSet, StatementRowViewSet
from apps.billable_time.api import BillableTimeViewSet, TimeSettlementViewSet
from apps.business_settings.api import SettingsViewSet
from apps.businesses.api import BusinessesView, BusinessModulesView
from apps.businesses.permissions import SystemAdministratorPermission
from apps.capital_accounts.api import (
    CapitalAccountViewSet,
    CapitalSubaccountViewSet,
    CapitalTransactionViewSet,
)
from apps.common.views import app_shell, json_error
from apps.credit_notes.api import CreditNoteViewSet
from apps.currencies.api import BusinessCurrencyViewSet, CurrencyCatalogView, ExchangeRateViewSet
from apps.custom_fields.api import CustomDocumentValuesView, FieldDefinitionViewSet, FieldValuesView
from apps.customer_portals.api import (
    CustomerPortalViewSet,
    PortalDocumentView,
    PortalGrantViewSet,
    PortalPublicView,
    PortalSessionView,
)
from apps.customers.api import CustomerViewSet
from apps.debit_notes.api import DebitNoteViewSet
from apps.delivery_notes.api import DeliveryNoteInvoiceLinkViewSet, DeliveryNoteViewSet
from apps.depreciation_entries.api import DepreciationEntryViewSet
from apps.divisions.api import DivisionViewSet
from apps.document_templates.api import DocumentPDFView, FooterViewSet, PresentationView, TemplateViewSet
from apps.emails.api import EmailMessageViewSet, EmailTemplateViewSet
from apps.employees.api import EmployeePaymentViewSet, EmployeeViewSet
from apps.expense_claims.api import ClaimReimbursementViewSet, ExpenseClaimsPayerViewSet, ExpenseClaimViewSet
from apps.extensions.api import ExtensionConfigurationViewSet, ExtensionViewSet
from apps.fixed_assets.api import (
    AssetAcquisitionViewSet,
    AssetComponentViewSet,
    AssetDisposalViewSet,
    FixedAssetViewSet,
)
from apps.folders.api import FolderMembershipViewSet, FolderViewSet
from apps.goods_receipts.api import GoodsReceiptInvoiceLinkViewSet, GoodsReceiptViewSet
from apps.intangible_assets.api import (
    IntangibleAcquisitionViewSet,
    IntangibleAssetViewSet,
    IntangibleDisposalViewSet,
)
from apps.integrations.api import (
    CredentialViewSet,
    DeliveryViewSet,
    EventCatalogView,
    EventViewSet,
    IntegrationMetricsView,
    SubscriptionViewSet,
    WebhookSettingsView,
)
from apps.inter_account_transfers.api import TransferViewSet
from apps.inventory_items.api import InventoryItemViewSet
from apps.inventory_kits.api import KitComponentViewSet, KitViewSet
from apps.inventory_locations.api import InventoryLocationViewSet
from apps.inventory_transfers.api import InventoryTransferViewSet
from apps.inventory_write_offs.api import InventoryWriteOffViewSet
from apps.investments.api import InvestmentTransactionViewSet, InvestmentValuationViewSet, InvestmentViewSet
from apps.journal_entries.api import JournalViewSet
from apps.late_payment_fees.api import FeeViewSet
from apps.ledger.api import (
    AccountGroupViewSet,
    AccountViewSet,
    PeriodViewSet,
    PostingViewSet,
    SequenceViewSet,
    TrialBalanceView,
)
from apps.non_inventory_items.api import NonInventoryItemViewSet
from apps.observability.views import live, metrics, ready
from apps.onboarding.api import GuideProgressView
from apps.opening_balances.api import OpeningViewSet
from apps.payments.api import PaymentViewSet
from apps.payslips.api import PayslipItemViewSet, PayslipViewSet
from apps.production_orders.api import ProductionViewSet
from apps.projects.api import ProjectBudgetViewSet, ProjectViewSet
from apps.purchase_invoices.api import PurchaseInvoiceViewSet
from apps.purchase_orders.api import PurchaseOrderViewSet
from apps.purchase_quotes.api import PurchaseQuoteViewSet
from apps.receipts.api import ReceiptViewSet
from apps.recurring_transactions.api import ScheduleViewSet
from apps.reports.api import (
    BalanceSheetView,
    BankBalancesView,
    DashboardView,
    GeneralLedgerView,
    PortfolioView,
    ProfitAndLossView,
    ReportOptionsView,
    SavedReportViewSet,
    TrialBalanceReportView,
)
from apps.sales_invoices.api import SalesInvoiceViewSet
from apps.sales_orders.api import SalesOrderViewSet
from apps.sales_quotes.api import SalesQuoteViewSet
from apps.search.api import DirectSearchView
from apps.special_accounts.api import SpecialAccountViewSet, SpecialTransactionViewSet
from apps.summary.api import SummaryView
from apps.summary.commercial import CommercialWorkView
from apps.suppliers.api import SupplierViewSet
from apps.support.api import SupportViewSet
from apps.taxes.api import TaxCalculationView, TaxCodeViewSet, TaxRateViewSet
from apps.users.api import LoginView, LogoutView, SessionView
from apps.withholding_tax_receipts.api import WithholdingReceiptViewSet

router = DefaultRouter(use_regex_path=False)
router.include_root_view = False
router.include_format_suffixes = False
for resource, viewset in (
    ("attachments", AttachmentViewSet),
    ("customers", CustomerViewSet),
    ("suppliers", SupplierViewSet),
    ("inventory_items", InventoryItemViewSet),
    ("inventory_kits", KitViewSet),
    ("inventory_kits/components", KitComponentViewSet),
    ("production_orders", ProductionViewSet),
    ("inventory_locations", InventoryLocationViewSet),
    ("goods_receipts", GoodsReceiptViewSet),
    ("goods_receipts/invoice_links", GoodsReceiptInvoiceLinkViewSet),
    ("delivery_notes", DeliveryNoteViewSet),
    ("delivery_notes/invoice_links", DeliveryNoteInvoiceLinkViewSet),
    ("inventory_transfers", InventoryTransferViewSet),
    ("inventory_write_offs", InventoryWriteOffViewSet),
    ("non_inventory_items", NonInventoryItemViewSet),
    ("sales_quotes", SalesQuoteViewSet),
    ("purchase_quotes", PurchaseQuoteViewSet),
    ("sales_orders", SalesOrderViewSet),
    ("purchase_orders", PurchaseOrderViewSet),
    ("sales_invoices", SalesInvoiceViewSet),
    ("credit_notes", CreditNoteViewSet),
    ("debit_notes", DebitNoteViewSet),
    ("purchase_invoices", PurchaseInvoiceViewSet),
    ("payments", PaymentViewSet),
    ("receipts", ReceiptViewSet),
    ("ledger/accounts", AccountViewSet),
    ("ledger/account_groups", AccountGroupViewSet),
    ("ledger/periods", PeriodViewSet),
    ("ledger/sequences", SequenceViewSet),
    ("ledger/postings", PostingViewSet),
    ("journal_entries", JournalViewSet),
    ("opening_balances", OpeningViewSet),
    ("currencies", BusinessCurrencyViewSet),
    ("currencies/rates", ExchangeRateViewSet),
    ("taxes/codes", TaxCodeViewSet),
    ("taxes/rates", TaxRateViewSet),
    ("divisions", DivisionViewSet),
    ("projects", ProjectViewSet),
    ("backups", BackupViewSet),
    ("late_payment_fees", FeeViewSet),
    ("folders", FolderViewSet),
    ("folders/memberships", FolderMembershipViewSet),
    ("support", SupportViewSet),
    ("extensions", ExtensionViewSet),
    ("extensions/configurations", ExtensionConfigurationViewSet),
    ("customer_portals", CustomerPortalViewSet),
    ("customer_portals/grants", PortalGrantViewSet),
    ("recurring_transactions", ScheduleViewSet),
    ("billable_time", BillableTimeViewSet),
    ("billable_time/settlements", TimeSettlementViewSet),
    ("withholding_tax_receipts", WithholdingReceiptViewSet),
    ("investments", InvestmentViewSet),
    ("investments/transactions", InvestmentTransactionViewSet),
    ("investments/valuations", InvestmentValuationViewSet),
    ("capital_accounts", CapitalAccountViewSet),
    ("capital_accounts/subaccounts", CapitalSubaccountViewSet),
    ("capital_accounts/transactions", CapitalTransactionViewSet),
    ("special_accounts", SpecialAccountViewSet),
    ("special_accounts/transactions", SpecialTransactionViewSet),
    ("employees", EmployeeViewSet),
    ("employees/payments", EmployeePaymentViewSet),
    ("payslips", PayslipViewSet),
    ("payslips/items", PayslipItemViewSet),
    ("expense_claims", ExpenseClaimViewSet),
    ("expense_claims/payers", ExpenseClaimsPayerViewSet),
    ("expense_claims/reimbursements", ClaimReimbursementViewSet),
    ("fixed_assets", FixedAssetViewSet),
    ("fixed_assets/acquisitions", AssetAcquisitionViewSet),
    ("fixed_assets/disposals", AssetDisposalViewSet),
    ("fixed_assets/components", AssetComponentViewSet),
    ("intangible_assets", IntangibleAssetViewSet),
    ("intangible_assets/acquisitions", IntangibleAcquisitionViewSet),
    ("intangible_assets/disposals", IntangibleDisposalViewSet),
    ("depreciation_entries", DepreciationEntryViewSet),
    ("amortization_entries", AmortizationEntryViewSet),
    ("bank_rules", BankRuleViewSet),
    ("bank_statement_rows", StatementRowViewSet),
    ("document_templates", TemplateViewSet),
    ("document_footers", FooterViewSet),
    ("email_templates", EmailTemplateViewSet),
    ("emails", EmailMessageViewSet),
    ("restore_jobs", RestoreViewSet),
    ("project_budgets", ProjectBudgetViewSet),
    ("bank_and_cash_accounts", BankAccountViewSet),
    ("inter_account_transfers", TransferViewSet),
    ("bank_reconciliations", ReconciliationViewSet),
    ("custom_fields/definitions", FieldDefinitionViewSet),
    ("business_settings", SettingsViewSet),
    ("audit", AuditViewSet),
    ("reports/saved", SavedReportViewSet),
    ("integrations/webhook_subscriptions", SubscriptionViewSet),
    ("integrations/deliveries", DeliveryViewSet),
    ("integrations/events", EventViewSet),
    ("integrations/credentials", CredentialViewSet),
):
    router.register(resource, viewset, basename=resource.replace("/", "_"))

business_urls: list[URLPattern | URLResolver] = [
    path("modules/", BusinessModulesView.as_view()),
    path("document_presentations/<str:resource>/<uuid:document_id>/", PresentationView.as_view()),
    path("document_pdf/<str:resource>/<uuid:document_id>/", DocumentPDFView.as_view()),
    path("search/", DirectSearchView.as_view()),
    path("summary/", SummaryView.as_view()),
    path("commercial_work/", CommercialWorkView.as_view()),
    path("ledger/trial_balance/", TrialBalanceView.as_view()),
    path("reports/trial_balance/", TrialBalanceReportView.as_view()),
    path("reports/balance_sheet/", BalanceSheetView.as_view()),
    path("reports/profit_and_loss/", ProfitAndLossView.as_view()),
    path("reports/general_ledger/", GeneralLedgerView.as_view()),
    path("reports/portfolio/", PortfolioView.as_view()),
    path("reports/bank_balances/", BankBalancesView.as_view()),
    path("reports/dashboard/", DashboardView.as_view()),
    path("reports/options/<str:kind>/", ReportOptionsView.as_view()),
    path("currencies/catalog/", CurrencyCatalogView.as_view()),
    path("taxes/calculate/", TaxCalculationView.as_view()),
    path("custom_fields/values/<str:resource>/<uuid:record_id>/", FieldValuesView.as_view()),
    path("custom_fields/document_values/<str:resource>/<uuid:record_id>/", CustomDocumentValuesView.as_view()),
    path("integrations/settings/", WebhookSettingsView.as_view()),
    path("integrations/catalog/", EventCatalogView.as_view()),
    path("integrations/metrics/", IntegrationMetricsView.as_view()),
    path("", include(router.urls)),
]


def api_not_found(request):
    return json_error("not_found", "Recurso no encontrado.", 404)


urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", ready),
    path("health/live/", live),
    path("health/ready/", ready),
    path("metrics/", metrics),
    path("api/v1/portal/<uuid:portal_id>/session/", PortalSessionView.as_view()),
    path("api/v1/portal/<uuid:portal_id>/", PortalPublicView.as_view()),
    path("api/v1/portal/<uuid:portal_id>/documents/<str:resource>/<uuid:document_id>/", PortalDocumentView.as_view()),
    path("api/v1/auth/session/", SessionView.as_view()),
    path("api/v1/auth/onboarding/", GuideProgressView.as_view()),
    path("api/v1/auth/login/", LoginView.as_view()),
    path("api/v1/auth/logout/", LogoutView.as_view()),
    path("api/v1/businesses/", BusinessesView.as_view()),
    path("api/v1/businesses/<uuid:business_id>/", include(business_urls)),
    path("api/schema.yaml", SpectacularYAMLAPIView.as_view(
        authentication_classes=[SessionAuthentication], permission_classes=[SystemAdministratorPermission],
    )),
    re_path(r"^api/.*$", api_not_found),
    re_path(r"^(?!api/|admin/|static/|ws/|health/|metrics/).*$", app_shell),
]

handler404 = "apps.common.views.not_found"
handler500 = "apps.common.views.server_error"
