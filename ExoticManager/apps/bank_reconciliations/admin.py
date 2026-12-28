from django.contrib import admin

from apps.bank_reconciliations.models import BankReconciliation, ReconciliationLine
from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin


@admin.register(BankReconciliation)
class ReconciliationAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["reference", "business", "statement_date", "status"]
    list_filter = ["business", "status"]
    search_fields = ["reference"]
    exact_field = "reference"


admin.site.register(ReconciliationLine, ReadOnlyAdmin)
