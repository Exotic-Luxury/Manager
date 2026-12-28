from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.inventory_items.models import (
    InventoryItem,
    InventoryUnitCost,
    InventoryValueAdjustment,
    StockCostAllocation,
    StockCostLayer,
    StockMovement,
    UnvaluedInventorySource,
)


@admin.register(InventoryItem)
class InventoryItemAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["item_code", "business"]
    list_filter = ["business"]
    search_fields = ["item_code"]
    exact_field = "item_code"

admin.site.register(StockMovement, ReadOnlyAdmin)

admin.site.register(StockCostLayer, ReadOnlyAdmin)
admin.site.register(UnvaluedInventorySource, ReadOnlyAdmin)

admin.site.register(StockCostAllocation, ReadOnlyAdmin)

admin.site.register(InventoryUnitCost, ReadOnlyAdmin)
admin.site.register(InventoryValueAdjustment, ReadOnlyAdmin)
