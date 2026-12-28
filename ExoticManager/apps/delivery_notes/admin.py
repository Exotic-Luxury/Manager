from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.delivery_notes.models import DeliveryNote, DeliveryNoteInvoiceLink

admin.site.register(DeliveryNote, ReadOnlyAdmin)

admin.site.register(DeliveryNoteInvoiceLink, ReadOnlyAdmin)
