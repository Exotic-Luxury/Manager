from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.customer_portals.models import CustomerPortal, PortalAccessGrant

admin.site.register(CustomerPortal, ReadOnlyAdmin)


@admin.register(PortalAccessGrant)
class GrantAdmin(ReadOnlyAdmin):
    exclude = ("token_digest",)
