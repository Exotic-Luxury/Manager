from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin, SuperuserAdmin
from apps.currencies.models import BusinessCurrency, Currency, ExchangeRate


@admin.register(Currency)
class CurrencyAdmin(SuperuserAdmin):
    list_display = ["code", "name", "decimal_places"]

    def get_readonly_fields(self, request, obj=None):
        return ("code", "decimal_places") if obj else ()

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(BusinessCurrency, ReadOnlyAdmin)
admin.site.register(ExchangeRate, ReadOnlyAdmin)
