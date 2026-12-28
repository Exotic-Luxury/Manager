from django.contrib import admin

from apps.amortization_entries.models import AmortizationEntry, AmortizationLine
from apps.common.admin import ReadOnlyAdmin

admin.site.register(AmortizationEntry, ReadOnlyAdmin)
admin.site.register(AmortizationLine, ReadOnlyAdmin)
