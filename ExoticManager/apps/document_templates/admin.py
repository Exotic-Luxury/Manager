from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.document_templates.models import DocumentFooter, DocumentPresentation, DocumentTemplate

admin.site.register(DocumentFooter, ReadOnlyAdmin)
admin.site.register(DocumentTemplate, ReadOnlyAdmin)
admin.site.register(DocumentPresentation, ReadOnlyAdmin)
