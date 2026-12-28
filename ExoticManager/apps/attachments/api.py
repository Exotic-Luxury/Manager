from hashlib import sha256
from io import BytesIO
from typing import Any, cast
from uuid import UUID

from django.db.models import Q
from django.http import FileResponse, Http404
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema, extend_schema_view
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from apps.attachments.models import Attachment
from apps.attachments.services import MAX_FILE_BYTES, TARGETS, remove, target, upload
from apps.businesses.access import module_access
from apps.businesses.models import BusinessMembership, Role
from apps.common.catalog_api import TenantViewSet
from apps.common.concurrency import expected_version
from apps.common.filters import validate_query
from apps.common.json_contract import StrictSerializer
from apps.ledger.api import VERSION
from apps.users.models import User


class AttachmentUpload(StrictSerializer):
    document_resource = serializers.ChoiceField(choices=tuple(TARGETS))
    document_id = serializers.UUIDField()
    file = serializers.FileField(max_length=255, allow_empty_file=False)

    def validate_file(self, value):
        if value.size > MAX_FILE_BYTES:
            raise serializers.ValidationError("El archivo supera 4 MiB.")
        return value


class AttachmentSerializer(serializers.ModelSerializer):
    size = serializers.IntegerField(source="file.size", read_only=True)
    sha256 = serializers.CharField(source="file.sha256", read_only=True)
    can_remove = serializers.SerializerMethodField()

    class Meta:
        model = Attachment
        fields = (
            "id", "name", "kind", "document_resource", "document_id", "content_type",
            "size", "sha256", "version", "created_at", "can_remove",
        )
        read_only_fields = fields

    def get_can_remove(self, obj: Attachment) -> bool:
        write_resources = self.context.get("write_resources", set())
        return obj.kind == "upload" and "attachments" in write_resources and obj.document_resource in write_resources


@extend_schema_view(
    list=extend_schema(parameters=[OpenApiParameter("document_resource", str), OpenApiParameter("document_id", UUID)]),
    create=extend_schema(request={"multipart/form-data": AttachmentUpload}, responses={201: AttachmentSerializer}),
    destroy=extend_schema(parameters=[VERSION]),
)
class AttachmentViewSet(TenantViewSet, viewsets.ModelViewSet):
    resource = "attachments"
    queryset = Attachment.objects.select_related("file").defer("file__content")
    serializer_class = AttachmentSerializer
    parser_classes = [MultiPartParser]
    http_method_names = ["get", "post", "delete", "head", "options"]

    def grants(self):
        return module_access(cast(User, self.request.user), self.business())

    def get_serializer_context(self):
        context = dict(super().get_serializer_context())
        if not getattr(self, "swagger_fake_view", False):
            context["write_resources"] = {grant.code for grant in self.grants() if grant.can_edit}
        return context

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        business = self.business()
        user = cast(User, self.request.user)
        codes = {grant.code for grant in module_access(user, business)}
        owner = user.service_credential is None and (
            user.is_superuser or BusinessMembership.objects.filter(business=business, user=user, role=Role.OWNER).exists()
        )
        access = Q(document_resource__in=codes & TARGETS.keys())
        if owner:
            access |= Q(document_id__isnull=True)
        queryset = self.queryset.filter(business=business).filter(access)
        if self.action == "list":
            validate_query(self.request, {"document_resource", "document_id", "page", "page_size"})
            params = self.request.query_params
            if "document_resource" in params or "document_id" in params:
                resource = serializers.ChoiceField(choices=tuple(TARGETS)).run_validation(params.get("document_resource"))
                key = serializers.UUIDField().run_validation(params.get("document_id"))
                target(business, user, resource, key)
                queryset = queryset.filter(document_resource=resource, document_id=key)
        return queryset

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        for field in request.data:
            if hasattr(request.data, "getlist") and len(request.data.getlist(field)) != 1:
                raise serializers.ValidationError({field: "El campo debe aparecer una sola vez."})
        serializer = AttachmentUpload(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        file = data["file"]
        result = upload(
            business=self.business(write=True), actor=cast(User, request.user),
            resource=data["document_resource"], document_id=data["document_id"], name=file.name,
            content_type=file.content_type or "", content=file.read(MAX_FILE_BYTES + 1),
        )
        return Response(self.get_serializer(result).data, status=201, headers={"ETag": f'"{result.version}"'})

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        row = self.get_object()
        remove(business=self.business(write=True), actor=cast(User, request.user), key=row.pk, version=expected_version(request))
        return Response(status=204)

    @extend_schema(responses={(200, "application/octet-stream"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def download(self, request: Request, **kwargs: Any) -> FileResponse:
        row = self.get_object()
        content = bytes(row.file.content)
        if len(content) != row.file.size or sha256(content).hexdigest() != row.file.sha256:
            raise Http404
        response = FileResponse(BytesIO(content), as_attachment=True, filename=row.name, content_type="application/octet-stream")
        response["Cache-Control"] = "private, no-store"
        return response
