from django.contrib import admin

from apps.businesses.models import Business, BusinessMembership, BusinessModule, MembershipModule
from apps.businesses.services import initialize_business
from apps.common.admin import SuperuserAdmin


@admin.register(Business)
class BusinessAdmin(SuperuserAdmin):
    list_display = ["name", "currency_code", "is_active"]

    def get_readonly_fields(self, request, obj=None):
        return ("currency_code", "migration_status") if obj else ("migration_status",)

    def has_change_permission(self, request, obj=None):
        return super().has_change_permission(request, obj) and (
            obj is None or obj.migration_status == "active"
        )

    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and (
            obj is None or obj.migration_status == "active"
        )

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        initialize_business(obj)


admin.site.register(BusinessMembership, SuperuserAdmin)
admin.site.register(BusinessModule, SuperuserAdmin)
admin.site.register(MembershipModule, SuperuserAdmin)
