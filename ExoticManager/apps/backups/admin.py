from django.contrib import admin

from apps.backups.models import BackupJob, RestoreJob
from apps.common.admin import ReadOnlyAdmin


class PlatformRecoveryAdmin(ReadOnlyAdmin):
    def has_view_permission(self, request, obj=None):
        return bool(request.user.is_superuser)

    def has_module_permission(self, request):
        return self.has_view_permission(request)


admin.site.register(BackupJob, PlatformRecoveryAdmin)
admin.site.register(RestoreJob, PlatformRecoveryAdmin)
