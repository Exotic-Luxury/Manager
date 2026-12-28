from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.reports.models import SavedReport

admin.site.register(SavedReport, ReadOnlyAdmin)
