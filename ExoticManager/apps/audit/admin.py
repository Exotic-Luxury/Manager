from django.contrib import admin

from apps.audit.models import AuditEntry
from apps.common.admin import ReadOnlyAdmin

admin.site.register(AuditEntry, ReadOnlyAdmin)
