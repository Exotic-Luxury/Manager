import json
from typing import Any

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError

from apps.businesses.models import Business
from apps.document_templates.models import DocumentFooter, DocumentPresentation, DocumentTemplate
from apps.document_templates.registry import MODELS


class Command(BaseCommand):
    help = "Comprueba las relaciones de presentación por empresa y tipo documental."

    def handle(self, *args: Any, **options: Any) -> None:
        results = []
        for business in Business.objects.all():
            rows = (
                DocumentPresentation.objects.filter(business=business)
                .select_related("template")
                .prefetch_related("footers__footer")
            )
            for row in rows:
                label = MODELS.get(row.resource)
                if (
                    not label
                    or not apps.get_model(label)
                    ._default_manager.filter(business=business, pk=row.document_id)
                    .exists()
                ):
                    raise CommandError(f"Presentación {row.pk} sin documento.")
                if row.template and (
                    row.template.business_id != business.pk or row.template.resource != row.resource
                ):
                    raise CommandError(f"Plantilla inválida: {row.pk}")
                for footer in row.footers.all():
                    if (
                        footer.business_id != business.pk
                        or footer.footer.business_id != business.pk
                        or footer.resource != row.resource
                        or footer.footer.resource != row.resource
                    ):
                        raise CommandError(f"Pie de página inválido: {row.pk}")
            results.append(
                {
                    "business_id": str(business.pk),
                    "presentations": len(rows),
                    "templates": DocumentTemplate.objects.filter(business=business).count(),
                    "footers": DocumentFooter.objects.filter(business=business).count(),
                }
            )
        self.stdout.write(json.dumps({"businesses": results}))
