from django.contrib import admin

from apps.common.admin import ExactSearchAdmin, ReadOnlyAdmin
from apps.payments.models import Payment, PaymentAllocation, PaymentLine


@admin.register(Payment)
class PaymentAdmin(ExactSearchAdmin, ReadOnlyAdmin):
    list_display = ["reference", "business", "document_date", "status"]
    list_filter = ["business", "status"]
    search_fields = ["reference"]
    exact_field = "reference"


admin.site.register(PaymentLine, ReadOnlyAdmin)
admin.site.register(PaymentAllocation, ReadOnlyAdmin)
