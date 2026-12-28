from typing import Any, cast

from django.http import FileResponse, Http404
from drf_spectacular.utils import OpenApiTypes, extend_schema, extend_schema_view
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.backups.database import archive_checksum
from apps.backups.models import BackupJob, JobStatus, RestoreJob
from apps.backups.services import archive_path, request_backup, request_restore
from apps.common.catalog_api import TenantViewSet
from apps.common.filters import validate_query
from apps.common.json_contract import StrictSerializer
from apps.users.models import User


class EmptyJobRequest(StrictSerializer):
    pass


class BackupSerializer(serializers.ModelSerializer):
    class Meta:
        model = BackupJob
        fields = [
            "id",
            "status",
            "attempts",
            "created_at",
            "started_at",
            "finished_at",
            "error",
            "source_database",
            "file_size",
            "sha256",
        ]
        read_only_fields = fields


class RestoreSerializer(serializers.ModelSerializer):
    backup_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = RestoreJob
        fields = [
            "id",
            "backup_id",
            "status",
            "attempts",
            "created_at",
            "started_at",
            "finished_at",
            "error",
            "target_database",
            "verification",
        ]
        read_only_fields = fields


@extend_schema_view(create=extend_schema(request=EmptyJobRequest, responses={202: BackupSerializer}))
class BackupViewSet(TenantViewSet, viewsets.ReadOnlyModelViewSet):
    resource = "backups"
    queryset = BackupJob.objects.defer("fingerprint")
    serializer_class = BackupSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        if not getattr(self, "swagger_fake_view", False) and self.action == "list":
            validate_query(self.request, {"page", "page_size"})
        return queryset

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = EmptyJobRequest(data=request.data)
        serializer.is_valid(raise_exception=True)
        job = request_backup(self.business(write=True), cast(User, request.user))
        return Response(BackupSerializer(job).data, status=202)

    @extend_schema(request=EmptyJobRequest, responses={202: RestoreSerializer})
    @action(detail=True, methods=["post"])
    def restore(self, request: Request, **kwargs: Any) -> Response:
        serializer = EmptyJobRequest(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.business(write=True)
        job = request_restore(self.get_object(), cast(User, request.user))
        return Response(RestoreSerializer(job).data, status=202)

    @extend_schema(responses={(200, "application/octet-stream"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def download(self, request: Request, **kwargs: Any) -> FileResponse:
        job = self.get_object()
        path = archive_path(job)
        if (
            job.status != JobStatus.SUCCEEDED
            or not path.is_file()
            or path.stat().st_size != job.file_size
            or archive_checksum(path) != job.sha256
        ):
            raise Http404
        response = FileResponse(
            path.open("rb"),
            as_attachment=True,
            filename=f"exoticmanager-{job.pk}.dump",
            content_type="application/octet-stream",
        )
        response["Cache-Control"] = "private, no-store"
        return response


class RestoreViewSet(TenantViewSet, viewsets.ReadOnlyModelViewSet):
    resource = "backups"
    queryset = RestoreJob.objects.all()
    serializer_class = RestoreSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        if not getattr(self, "swagger_fake_view", False) and self.action == "list":
            validate_query(self.request, {"page", "page_size"})
        return queryset
