from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.emails.models import EmailDelivery, EmailMessage, EmailTemplate


@admin.register(EmailMessage)
class EmailMessageAdmin(ReadOnlyAdmin):
    list_display = ("subject", "business", "sent_at")


admin.site.register(EmailTemplate, ReadOnlyAdmin)
admin.site.register(EmailDelivery, ReadOnlyAdmin)
