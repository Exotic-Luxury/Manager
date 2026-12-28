from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.onboarding.models import GuideProgress


@admin.register(GuideProgress)
class GuideProgressAdmin(ReadOnlyAdmin):
    list_display = ["user", "guide_version", "status", "step", "updated_at"]
    list_filter = ["status", "guide_version"]
    search_fields = ["user__username"]
