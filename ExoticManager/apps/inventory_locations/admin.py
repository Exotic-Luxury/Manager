from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.inventory_locations.models import InventoryLocation

admin.site.register(InventoryLocation, ReadOnlyAdmin)
