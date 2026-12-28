from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.specialized.models import DimensionAllocation, ExpectedPostingLine, SpecializedSource

admin.site.register(SpecializedSource, ReadOnlyAdmin)
admin.site.register(ExpectedPostingLine, ReadOnlyAdmin)
admin.site.register(DimensionAllocation, ReadOnlyAdmin)
