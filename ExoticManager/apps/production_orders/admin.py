from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.production_orders.models import ProductionOrder, ProductionOrderLine

admin.site.register(ProductionOrder, ReadOnlyAdmin)
admin.site.register(ProductionOrderLine, ReadOnlyAdmin)
