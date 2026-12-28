from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.debit_notes.models import DebitNote, DebitNoteApplication, DebitNoteLine


@admin.register(DebitNote)
class DebitNoteAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    exact_field = "reference"
    search_fields = ["reference"]
    list_display = ["reference", "business", "document_date", "status", "total"]
    list_filter = ["business", "status"]


admin.site.register(DebitNoteLine, ReadOnlyAdmin)

admin.site.register(DebitNoteApplication, ReadOnlyAdmin)
