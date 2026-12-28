from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.recurring_transactions.models import RecurringOccurrence, RecurringSchedule

admin.site.register(RecurringSchedule, ReadOnlyAdmin)
admin.site.register(RecurringOccurrence, ReadOnlyAdmin)
