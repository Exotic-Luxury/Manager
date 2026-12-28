from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.journal_entries.models import JournalEntry, JournalEntryLine

admin.site.register(JournalEntry, ReadOnlyAdmin)
admin.site.register(JournalEntryLine, ReadOnlyAdmin)
