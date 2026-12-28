from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.inter_account_transfers.models import InterAccountTransfer


@admin.register(InterAccountTransfer)
class TransferAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["reference", "business", "document_date", "status"]
    list_filter = ["business", "status"]
    search_fields = ["reference"]
    exact_field = "reference"
