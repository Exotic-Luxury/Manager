from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.depreciation_entries.models import DepreciationEntry, DepreciationLine

admin.site.register(DepreciationEntry, ReadOnlyAdmin)
admin.site.register(DepreciationLine, ReadOnlyAdmin)
