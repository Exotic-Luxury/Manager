from io import BytesIO

from django.contrib import admin
from django.http import FileResponse, Http404
from django.urls import path, reverse
from django.utils.html import format_html

from apps.attachments.models import Attachment, StoredFile
from apps.common.admin import ReadOnlyAdmin
from apps.legacy_import.dataset import sha


@admin.register(Attachment)
class AttachmentAdmin(ReadOnlyAdmin):
    list_display = ("name", "business", "kind", "legacy_id", "download_link")

    @admin.display(description="Archivo")
    def download_link(self, obj: Attachment):
        url = reverse("admin:legacy_attachment_download", args=[obj.pk])
        return format_html('<a href="{}">Descargar</a>', url)

    def get_urls(self):
        return [
            path(
                "<uuid:attachment_id>/download/",
                self.admin_site.admin_view(self.download),
                name="legacy_attachment_download",
            )
        ] + super().get_urls()

    def download(self, request, attachment_id):
        if not request.user.is_superuser:
            raise Http404
        attachment = Attachment.objects.select_related("file").filter(pk=attachment_id).first()
        if not attachment or attachment.business_id != attachment.file.business_id:
            raise Http404
        content = bytes(attachment.file.content)
        if len(content) != attachment.file.size or sha(content) != attachment.file.sha256:
            raise Http404
        response = FileResponse(
            BytesIO(content),
            as_attachment=True,
            filename=attachment.name,
            content_type="application/octet-stream",
        )
        response["Cache-Control"] = "private, no-store"
        return response


@admin.register(StoredFile)
class StoredFileAdmin(ReadOnlyAdmin):
    list_display = ("sha256", "business", "size")
    exclude = ("content",)
