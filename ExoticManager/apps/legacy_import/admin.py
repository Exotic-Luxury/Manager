from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.legacy_import.models import ImportCheckpoint, ImportIssue, ImportRun, LegacyObjectMap


@admin.register(ImportRun)
class ImportRunAdmin(ReadOnlyAdmin):
    list_display = ("business", "status", "source_version", "created_at")
    list_filter = ("status",)


@admin.register(LegacyObjectMap)
class ObjectMapAdmin(ReadOnlyAdmin):
    list_display = ("source_object_id", "source_type", "destination_model", "status")
    list_filter = ("source_type", "status")
    search_fields = ("source_object_id", "destination_id")


admin.site.register(ImportCheckpoint, ReadOnlyAdmin)
admin.site.register(ImportIssue, ReadOnlyAdmin)
