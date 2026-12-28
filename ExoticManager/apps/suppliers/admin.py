from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.suppliers.models import Supplier


@admin.register(Supplier)
class SupplierAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["code", "business"]
    list_filter = ["business"]
    search_fields = ["code"]
    exact_field = "code"
