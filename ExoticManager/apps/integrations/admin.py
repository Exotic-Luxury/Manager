from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.integrations.models import (
    DomainEvent,
    WebhookAttempt,
    WebhookDelivery,
    WebhookSettings,
    WebhookSubscription,
    WorkerHeartbeat,
)


@admin.register(WebhookSubscription)
class WebhookSubscriptionAdmin(ReadOnlyAdmin):
    exclude = ["secret"]
    list_display = ["name", "business", "is_active"]


admin.site.register(DomainEvent, ReadOnlyAdmin)
admin.site.register(WebhookDelivery, ReadOnlyAdmin)
admin.site.register(WebhookAttempt, ReadOnlyAdmin)

admin.site.register(WebhookSettings, ReadOnlyAdmin)
admin.site.register(WorkerHeartbeat, ReadOnlyAdmin)
