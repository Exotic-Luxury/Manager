from io import BytesIO
from typing import Any, cast

from django.db.models import Q
from django.http import FileResponse, Http404
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema, extend_schema_view
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.businesses.access import module_access
from apps.businesses.models import BusinessMembership, Role
from apps.common.catalog_api import CatalogViewSet, TenantViewSet
from apps.common.filters import validate_query
from apps.common.json_contract import StrictModelSerializer, StrictSerializer
from apps.document_templates.models import DocumentResource
from apps.emails.models import EmailMessage, EmailTemplate
from apps.emails.operations import preview, queue_email
from apps.users.models import User


class EmailTemplateSerializer(StrictModelSerializer):
    class Meta:
        model = EmailTemplate
        fields = [
            "id",
            "name",
            "resource",
            "subject",
            "body",
            "is_active",
            "legacy_subject",
            "legacy_body",
            "version",
        ]
        read_only_fields = ["id", "legacy_subject", "legacy_body", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("resource", str)]))
class EmailTemplateViewSet(CatalogViewSet):
    resource = "emails"
    queryset = EmailTemplate.objects.all()
    serializer_class = EmailTemplateSerializer
    exact_fields = ("resource",)


class EmailMessageSerializer(serializers.ModelSerializer):
    status = serializers.SerializerMethodField()
    error = serializers.SerializerMethodField()
    pdf_sha256 = serializers.SerializerMethodField()

    class Meta:
        model = EmailMessage
        fields = [
            "id",
            "legacy_id",
            "document_resource",
            "document_id",
            "sender",
            "recipient",
            "subject",
            "body",
            "filename",
            "sent_at",
            "created_at",
            "status",
            "error",
            "pdf_sha256",
        ]
        read_only_fields = fields

    def get_status(self, obj: EmailMessage) -> str:
        return "historical" if obj.legacy_id else obj.delivery.status

    def get_error(self, obj: EmailMessage) -> str:
        return "" if obj.legacy_id else obj.delivery.error

    def get_pdf_sha256(self, obj: EmailMessage) -> str:
        return "" if obj.legacy_id else obj.delivery.pdf_sha256


class PreviewInput(StrictSerializer):
    resource = serializers.ChoiceField(choices=DocumentResource.choices)
    document_id = serializers.UUIDField()
    template_id = serializers.UUIDField(allow_null=True, required=False, default=None)


class PreviewOutput(serializers.Serializer):
    recipient = serializers.CharField()
    subject = serializers.CharField()
    body = serializers.CharField()


class QueueInput(StrictSerializer):
    resource = serializers.ChoiceField(choices=DocumentResource.choices)
    document_id = serializers.UUIDField()
    request_id = serializers.UUIDField()
    recipient = serializers.EmailField(max_length=254)
    subject = serializers.CharField(max_length=255)
    body = serializers.CharField(max_length=20000, allow_blank=True)


@extend_schema_view(
    create=extend_schema(request=QueueInput, responses={202: EmailMessageSerializer}),
    list=extend_schema(
        parameters=[
            OpenApiParameter("document_resource", str),
            OpenApiParameter("document_id", OpenApiTypes.UUID),
        ]
    ),
)
class EmailMessageViewSet(TenantViewSet, viewsets.ReadOnlyModelViewSet):
    read_actions = ("preview",)
    resource = "emails"
    queryset = EmailMessage.objects.select_related("delivery").defer("delivery__pdf")
    serializer_class = EmailMessageSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return queryset
        business = self.business()
        actor = cast(User, self.request.user)
        resources = {grant.code for grant in module_access(actor, business)}
        grants = Q(document_resource__in=resources)
        if actor.service_credential is None and (
            actor.is_superuser
            or BusinessMembership.objects.filter(user=actor, business=business, role=Role.OWNER).exists()
        ):
            grants |= Q(document_resource="", legacy_id__isnull=False)
        queryset = queryset.filter(grants)
        if self.action == "list":
            validate_query(self.request, {"page", "page_size", "document_resource", "document_id"})
            params = self.request.query_params
            if "document_resource" in params:
                resource = serializers.ChoiceField(choices=DocumentResource.choices).run_validation(
                    params["document_resource"]
                )
                queryset = queryset.filter(document_resource=resource)
            if "document_id" in params:
                queryset = queryset.filter(
                    document_id=serializers.UUIDField().run_validation(params["document_id"])
                )
        return queryset

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = QueueInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        message = queue_email(
            business=self.business(write=True), actor=cast(User, request.user), **serializer.validated_data
        )
        return Response(EmailMessageSerializer(message).data, status=202)

    @extend_schema(request=PreviewInput, responses=PreviewOutput)
    @action(detail=False, methods=["post"])
    def preview(self, request: Request, **kwargs: Any) -> Response:
        serializer = PreviewInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            PreviewOutput(
                preview(self.business(), cast(User, request.user), **serializer.validated_data)
            ).data
        )

    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"])
    def download(self, request: Request, **kwargs: Any) -> FileResponse:
        from hashlib import sha256

        message = self.get_object()
        if message.legacy_id:
            raise Http404
        content = bytes(message.delivery.pdf)
        if sha256(content).hexdigest() != message.delivery.pdf_sha256:
            raise Http404
        response = FileResponse(
            BytesIO(content), as_attachment=True, filename=message.filename, content_type="application/pdf"
        )
        response["Cache-Control"] = "private, no-store"
        return response
