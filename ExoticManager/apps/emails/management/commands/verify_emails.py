import json
from hashlib import sha256
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.businesses.models import Business
from apps.emails.models import DeliveryState, EmailDelivery, EmailMessage, EmailTemplate


class Command(BaseCommand):
    help = "Comprueba las huellas de los PDF enviados y el estado de la correspondencia operativa."

    def handle(self, *args: Any, **options: Any) -> None:
        results = []
        for business in Business.objects.all():
            messages = EmailMessage.objects.filter(business=business)
            if messages.filter(legacy_id__isnull=True, delivery__isnull=True).exists():
                raise CommandError(f"Correspondencia sin entrega en {business.pk}.")
            deliveries = EmailDelivery.objects.filter(business=business).select_related("message")
            for row in deliveries.iterator(chunk_size=100):
                if (
                    row.message.business_id != business.pk
                    or row.message.legacy_id
                    or not bytes(row.pdf).startswith(b"%PDF")
                    or sha256(bytes(row.pdf)).hexdigest() != row.pdf_sha256
                    or (row.status == DeliveryState.SENT) != (row.message.sent_at is not None)
                ):
                    raise CommandError(f"Entrega inconsistente: {row.pk}")
            results.append(
                {
                    "business_id": str(business.pk),
                    "historical": messages.filter(legacy_id__isnull=False).count(),
                    "operational": messages.filter(legacy_id__isnull=True).count(),
                    "templates": EmailTemplate.objects.filter(business=business).count(),
                    "sent": deliveries.filter(status=DeliveryState.SENT).count(),
                }
            )
        self.stdout.write(json.dumps({"businesses": results}))
