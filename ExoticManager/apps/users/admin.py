from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from apps.common.admin import ReadOnlyAdmin, SuperuserAdmin
from apps.users.models import ServiceCredential, User


class ExoticUserAdmin(SuperuserAdmin, UserAdmin):
    pass


admin.site.register(User, ExoticUserAdmin)


@admin.register(ServiceCredential)
class ServiceCredentialAdmin(ReadOnlyAdmin):
    exclude = ["secret_digest"]
    list_display = ["name", "business", "expires_at", "revoked_at"]
