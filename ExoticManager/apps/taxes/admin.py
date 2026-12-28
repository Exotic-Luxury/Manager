from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.taxes.models import TaxCode, TaxComponent, TaxRate

admin.site.register(TaxCode, ReadOnlyAdmin)
admin.site.register(TaxRate, ReadOnlyAdmin)
admin.site.register(TaxComponent, ReadOnlyAdmin)
