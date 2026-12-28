from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.receipts.models import Receipt, ReceiptAllocation, ReceiptLine


@admin.register(Receipt)
class ReceiptAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["reference", "business", "document_date", "status"]
    list_filter = ["business", "status"]
    search_fields = ["reference"]
    exact_field = "reference"


admin.site.register(ReceiptLine, ReadOnlyAdmin)
admin.site.register(ReceiptAllocation, ReadOnlyAdmin)
