from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.customers.models import Customer


@admin.register(Customer)
class CustomerAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["name", "code", "business", "is_active", "version"]
    list_filter = ["business", "is_active"]
    search_fields = ["code"]
    exact_field = "code"
