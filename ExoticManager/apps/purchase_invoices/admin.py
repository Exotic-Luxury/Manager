from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.purchase_invoices.models import PurchaseInvoice, PurchaseInvoiceLine, PurchaseLandedCost


@admin.register(PurchaseInvoice)
class PurchaseInvoiceAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["reference", "business", "document_date", "status"]
    list_filter = ["business", "status"]
    search_fields = ["reference"]
    exact_field = "reference"


admin.site.register(PurchaseInvoiceLine, ReadOnlyAdmin)

admin.site.register(PurchaseLandedCost, ReadOnlyAdmin)
