import json
import os
from pathlib import Path
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.businesses.models import BusinessMembership
from apps.businesses.services import create_business
from apps.common.json_contract import validate_keys
from apps.search.selectors import IDENTIFIERS
from apps.users.models import User


class Command(BaseCommand):
    help = "Carga una empresa de demostración local con identificadores del ensayo de migración."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--snapshot", type=Path, required=True)
        parser.add_argument("--username", default="exotic_demo")

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG:
            raise CommandError("El comando está disponible únicamente en desarrollo local.")
        password = os.environ.get("EXOTIC_DEMO_PASSWORD")
        if not password or len(password) < 12:
            raise CommandError("Configure EXOTIC_DEMO_PASSWORD con al menos 12 caracteres.")
        dataset = json.loads(options["snapshot"].read_text())
        validate_keys(dataset)
        if dataset.get("schema_version") != 1:
            raise CommandError("Versión de dataset no admitida.")
        user, created = User.objects.get_or_create(username=options["username"])
        if not created and user.is_superuser:
            raise CommandError("No se puede modificar una cuenta administrativa.")
        membership = BusinessMembership.objects.filter(
            user=user, business__name="ExoticManager · Piloto"
        ).first()
        if not created and membership is None:
            raise CommandError("El usuario existente no pertenece a la empresa piloto.")
        user.set_password(password)
        user.save()
        business = (
            membership.business if membership else create_business(actor=user, name="ExoticManager · Piloto")
        )
        specs = {spec.resource.removesuffix("s"): spec for spec in IDENTIFIERS}
        for record in dataset["records"]:
            spec = specs[record["source_type"]]
            identifier = UUID(record["source_object_id"])
            previous = spec.model._default_manager.filter(pk=identifier).first()
            if previous is not None and getattr(previous, "business_id") != business.pk:
                raise CommandError(f"Colisión de identificador {identifier}")
            spec.model._default_manager.update_or_create(
                pk=identifier,
                defaults={
                    "business": business,
                    spec.field: record[spec.field],
                    spec.label: record["name"] or "",
                },
            )
        self.stdout.write(self.style.SUCCESS(f"Empresa piloto preparada: {business.pk}"))
