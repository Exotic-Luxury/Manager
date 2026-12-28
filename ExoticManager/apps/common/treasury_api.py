import json
from hashlib import sha256
from typing import Any, cast

from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response

from apps.audit.services import json_value
from apps.businesses.access import lock_business
from apps.common.catalog_api import CatalogViewSet
from apps.common.concurrency import IntegrityConflict
from apps.common.document_api import IDEMPOTENCY
from apps.common.models import DocumentCreateRequest
from apps.users.models import User


class TreasuryViewSet(CatalogViewSet):
    """Catalog-backed drafts with the same idempotency contract as accounting documents."""

    @extend_schema(parameters=[IDEMPOTENCY])
    @transaction.atomic
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        key = request.headers.get("Idempotency-Key")
        if key is None:
            return super().create(request, *args, **kwargs)
        if not key.strip() or len(key) > 128:
            raise serializers.ValidationError("Idempotency-Key inválida.")
        actor = cast(User, request.user)
        business = lock_business(actor, self.business(write=True), self.resource)
        request_hash = sha256(
            json.dumps(request.data, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        previous = DocumentCreateRequest.objects.filter(
            business=business, actor=actor, resource=self.resource, key=key
        ).first()
        if previous:
            if previous.request_hash != request_hash:
                raise IntegrityConflict("La clave de idempotencia fue utilizada con otra solicitud.")
            return Response(
                previous.response, status=201, headers={"ETag": f'"{previous.response["version"]}"'}
            )
        response = super().create(request, *args, **kwargs)
        DocumentCreateRequest.objects.create(
            business=business,
            actor=actor,
            resource=self.resource,
            key=key,
            request_hash=request_hash,
            response=json_value(response.data),
        )
        return response
