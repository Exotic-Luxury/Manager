from typing import cast

from django.db import transaction
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import lock_business, module_access
from apps.common.catalog import create_record, update_record
from apps.common.catalog_api import TenantViewSet
from apps.common.concurrency import expected_version, require_version
from apps.common.json_contract import StrictSerializer
from apps.ledger.api import VERSION
from apps.support.models import SupportMessage, SupportPriority, SupportRequest, SupportStatus
from apps.users.models import User


class SupportInput(StrictSerializer):
    title = serializers.CharField(max_length=160)
    description = serializers.CharField(max_length=12000)
    priority = serializers.ChoiceField(choices=SupportPriority.choices, default="normal")


class SupportUpdate(StrictSerializer):
    status = serializers.ChoiceField(choices=SupportStatus.choices)
    resolution = serializers.CharField(max_length=12000, allow_blank=True, default="")


class SupportMessageInput(StrictSerializer):
    body = serializers.CharField(max_length=12000)


class SupportMessageOutput(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.username")

    class Meta:
        model = SupportMessage
        fields = ["id", "author_name", "body", "created_at"]
        read_only_fields = fields


class SupportOutput(serializers.ModelSerializer):
    reporter_name = serializers.CharField(source="reporter.username")
    messages = SupportMessageOutput(many=True, read_only=True)

    class Meta:
        model = SupportRequest
        fields = [
            "id",
            "title",
            "description",
            "priority",
            "status",
            "resolution",
            "reporter_name",
            "created_at",
            "version",
            "messages",
        ]
        read_only_fields = fields


@extend_schema_view(create=extend_schema(request=SupportInput, responses={201: SupportOutput}))
class SupportViewSet(TenantViewSet, viewsets.ReadOnlyModelViewSet):
    queryset = SupportRequest.objects.select_related("reporter").prefetch_related("messages__author")
    serializer_class = SupportOutput
    resource = "support"

    def is_owner(self) -> bool:
        return any(
            grant.code == "support" and grant.can_administer
            for grant in module_access(cast(User, self.request.user), self.business())
        )

    def get_queryset(self):
        rows = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return rows
        return rows if self.is_owner() else rows.filter(reporter=self.request.user)

    def create(self, request, *args, **kwargs):
        actor = cast(User, request.user)
        serializer = SupportInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = create_record(
            SupportRequest,
            actor=actor,
            business=self.business(write=True),
            resource=self.resource,
            data={**serializer.validated_data, "reporter": actor},
        )
        return Response(SupportOutput(record).data, status=201, headers={"ETag": f'"{record.version}"'})

    @extend_schema(request=SupportUpdate, responses=SupportOutput, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def resolve(self, request, **kwargs):
        if not self.is_owner():
            raise serializers.ValidationError(
                "Solo un propietario de empresa puede actualizar la resolución."
            )
        item = self.get_object()
        serializer = SupportUpdate(data=request.data)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data["status"] == "resolved" and not serializer.validated_data["resolution"]:
            raise serializers.ValidationError("Describa la resolución.")
        record = update_record(
            SupportRequest,
            actor=cast(User, request.user),
            business=self.business(write=True),
            resource=self.resource,
            record_id=item.pk,
            version=expected_version(request),
            data=serializer.validated_data,
        )
        return Response(SupportOutput(record).data, headers={"ETag": f'"{record.version}"'})

    @extend_schema(request=SupportMessageInput, responses=SupportOutput, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def message(self, request, **kwargs):
        business = lock_business(cast(User, request.user), self.business(write=True), self.resource)
        item = SupportRequest.objects.select_for_update().get(pk=self.get_object().pk, business=business)
        require_version(item.version, expected_version(request))
        serializer = SupportMessageInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        before = model_snapshot(item)
        SupportMessage.objects.create(
            business=business, request=item, author=request.user, body=serializer.validated_data["body"]
        )
        item.version += 1
        item.save(update_fields=["version", "updated_at"])
        record_change(
            business=business,
            actor=request.user,
            resource=self.resource,
            object_id=item.pk,
            version=item.version,
            action="message_added",
            before=before,
            after=model_snapshot(item),
        )
        return Response(SupportOutput(item).data, headers={"ETag": f'"{item.version}"'})
