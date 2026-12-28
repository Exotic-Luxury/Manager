from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.credit_notes.models import CreditNote, CreditNoteApplication, CreditNoteLine


@admin.register(CreditNote)
class CreditNoteAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    exact_field = "reference"
    search_fields = ["reference"]
    list_display = ["reference", "business", "document_date", "status", "total"]
    list_filter = ["business", "status"]


admin.site.register(CreditNoteLine, ReadOnlyAdmin)

admin.site.register(CreditNoteApplication, ReadOnlyAdmin)
