from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.sales_invoices.models import SalesInvoice, SalesInvoiceLine


@admin.register(SalesInvoice)
class SalesInvoiceAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["reference", "business", "document_date", "status"]
    list_filter = ["business", "status"]
    search_fields = ["reference"]
    exact_field = "reference"


admin.site.register(SalesInvoiceLine, ReadOnlyAdmin)
