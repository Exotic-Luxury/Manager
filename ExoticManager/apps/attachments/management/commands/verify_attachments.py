import json
from typing import Any
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Exists, OuterRef

from apps.attachments.models import Attachment, StoredFile
from apps.attachments.services import TARGETS
from apps.businesses.models import Business


class Command(BaseCommand):
    help = "Comprueba los archivos y sus vínculos documentales en solo lectura."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--business-id", type=UUID)

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            businesses = Business.objects.all()
            if options["business_id"]:
                businesses = businesses.filter(pk=options["business_id"])
                if not businesses.exists():
                    raise CommandError("Empresa no encontrada.")
            results = []
            for business in businesses:
                files = StoredFile.objects.filter(business=business)
                links = Attachment.objects.filter(business=business)
                cursor.execute(
                    """SELECT count(*) FROM attachments_storedfile WHERE business_id=%s
                       AND (size<>octet_length(content) OR sha256<>encode(sha256(content),'hex'))""",
                    [business.pk],
                )
                damaged = cursor.fetchone()[0]
                invalid = links.exclude(document_resource="").exclude(document_resource__in=TARGETS).count()
                for resource, model in TARGETS.items():
                    targets = model._default_manager.filter(business=business, pk=OuterRef("document_id"))
                    invalid += links.filter(document_resource=resource).filter(~Exists(targets)).count()
                invalid += links.exclude(file__business=business).count()
                orphans = files.filter(~Exists(Attachment.objects.filter(file_id=OuterRef("pk")))).count()
                results.append({
                    "business_id": str(business.pk), "files": files.count(), "attachments": links.count(),
                    "uploaded": links.filter(kind="upload").count(), "damaged_files": damaged,
                    "invalid_links": invalid, "orphan_files": orphans,
                    "valid": damaged == invalid == orphans == 0,
                })
        self.stdout.write(json.dumps({"businesses": results}))
        if not all(result["valid"] for result in results):
            raise CommandError("Hay archivos o vínculos inconsistentes.")
