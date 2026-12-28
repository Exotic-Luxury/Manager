from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.sales_orders.models import SalesOrder, SalesOrderLine


@admin.register(SalesOrder)
class SalesOrderAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["reference", "business", "document_date", "status"]
    list_filter = ["business", "status"]
    search_fields = ["reference"]
    exact_field = "reference"


admin.site.register(SalesOrderLine, ReadOnlyAdmin)
