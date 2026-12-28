from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.inventory_write_offs.models import InventoryWriteOff


@admin.register(InventoryWriteOff)
class WriteOffAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["reference", "document_date", "business", "status", "total_base"]
    list_filter = ["business", "status"]
    search_fields = ["reference"]
    exact_field = "reference"
