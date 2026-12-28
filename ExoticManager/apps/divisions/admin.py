from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.divisions.models import Division

admin.site.register(Division, ReadOnlyAdmin)
