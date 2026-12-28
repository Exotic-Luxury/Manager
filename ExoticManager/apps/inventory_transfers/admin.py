from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.inventory_transfers.models import InventoryTransfer

admin.site.register(InventoryTransfer, ReadOnlyAdmin)
