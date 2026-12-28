from django.contrib import admin

from apps.business_settings.models import BusinessSettings
from apps.common.admin import ReadOnlyAdmin

admin.site.register(BusinessSettings, ReadOnlyAdmin)
