from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.purchase_quotes.models import PurchaseQuote, PurchaseQuoteLine


@admin.register(PurchaseQuote)
class PurchaseQuoteAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["reference", "business", "document_date", "status"]
    list_filter = ["business", "status"]
    search_fields = ["reference"]
    exact_field = "reference"


admin.site.register(PurchaseQuoteLine, ReadOnlyAdmin)
