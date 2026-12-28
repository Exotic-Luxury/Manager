from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.custom_fields.models import (
    CustomFieldDefinition,
    CustomFieldValue,
    ExtendedFieldRecord,
    ExtendedFieldValue,
)

admin.site.register(CustomFieldDefinition, ReadOnlyAdmin)
admin.site.register(CustomFieldValue, ReadOnlyAdmin)

admin.site.register(ExtendedFieldRecord, ReadOnlyAdmin)
admin.site.register(ExtendedFieldValue, ReadOnlyAdmin)
