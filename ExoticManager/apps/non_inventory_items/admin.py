from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.non_inventory_items.models import NonInventoryItem


@admin.register(NonInventoryItem)
class NonInventoryItemAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["code", "business"]
    list_filter = ["business"]
    search_fields = ["code"]
    exact_field = "code"
