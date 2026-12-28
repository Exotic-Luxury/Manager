from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.inventory_kits.models import InventoryKit, InventoryKitComponent

admin.site.register(InventoryKit, ReadOnlyAdmin)
admin.site.register(InventoryKitComponent, ReadOnlyAdmin)
