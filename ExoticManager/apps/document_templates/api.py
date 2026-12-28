from typing import cast
from uuid import UUID

from django.db import transaction
from django.http import FileResponse
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import get_business, lock_business
from apps.common.catalog_api import CatalogViewSet
from apps.common.concurrency import expected_version, require_version
from apps.common.json_contract import StrictModelSerializer, StrictSerializer
from apps.document_templates.models import (
    DocumentFooter,
    DocumentPresentation,
    DocumentTemplate,
    PresentationFooter,
)
from apps.document_templates.registry import document_for
from apps.document_templates.rendering import presentation_for, render_pdf
from apps.users.models import User


class TemplateSerializer(StrictModelSerializer):
    class Meta:
        model = DocumentTemplate
        fields = [
            "id",
            "name",
            "resource",
            "title",
            "header",
            "accent_color",
            "is_active",
            "legacy_markup",
            "version",
        ]
        read_only_fields = ["id", "legacy_markup", "version"]


class FooterSerializer(StrictModelSerializer):
    class Meta:
        model = DocumentFooter
        fields = ["id", "name", "resource", "content", "is_active", "legacy_markup", "version"]
        read_only_fields = ["id", "legacy_markup", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("resource", str)]))
class TemplateViewSet(CatalogViewSet):
    queryset = DocumentTemplate.objects.all()
    serializer_class = TemplateSerializer
    resource = "document_templates"
    exact_fields = ("resource",)


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("resource", str)]))
class FooterViewSet(CatalogViewSet):
    queryset = DocumentFooter.objects.all()
    serializer_class = FooterSerializer
    resource = "document_templates"
    exact_fields = ("resource",)


class PresentationInput(StrictSerializer):
    template_id = serializers.UUIDField(allow_null=True)
    footer_ids = serializers.ListField(child=serializers.UUIDField(), max_length=20)


class PresentationOutput(PresentationInput):
    version = serializers.IntegerField()
    title = serializers.CharField()
    header = serializers.CharField()
    footer = serializers.CharField()
    accent_color = serializers.CharField()


def output(business, resource, document_id):
    row = DocumentPresentation.objects.filter(
        business=business, resource=resource, document_id=document_id
    ).first()
    style = presentation_for(business, resource, document_id)
    return PresentationOutput(
        {
            "template_id": row.template_id if row else None,
            "footer_ids": list(row.footers.values_list("footer_id", flat=True)) if row else [],
            "version": row.version if row else 0,
            **vars(style),
        }
    ).data


class PresentationView(APIView):
    @staticmethod
    def access_module(kwargs):
        return kwargs["resource"]


    @extend_schema(responses=PresentationOutput)
    def get(self, request: Request, business_id: UUID, resource: str, document_id: UUID) -> Response:
        business = get_business(cast(User, request.user), business_id)
        document_for(business, cast(User, request.user), resource, document_id)
        return Response(output(business, resource, document_id))

    @extend_schema(
        request=PresentationInput,
        responses=PresentationOutput,
        parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER)],
    )
    @transaction.atomic
    def put(self, request: Request, business_id: UUID, resource: str, document_id: UUID) -> Response:
        actor = cast(User, request.user)
        business = lock_business(actor, get_business(actor, business_id), "document_templates")
        document_for(business, actor, resource, document_id, write=True)
        serializer = PresentationInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        row = (
            DocumentPresentation.objects.select_for_update()
            .filter(business=business, resource=resource, document_id=document_id)
            .first()
        )
        if row:
            require_version(row.version, expected_version(request))
        elif request.headers.get("If-Match") != '"0"':
            raise serializers.ValidationError('Envíe If-Match: "0" para crear la presentación.')
        before = (
            {
                **model_snapshot(row),
                "footer_ids": [str(key) for key in row.footers.values_list("footer_id", flat=True)],
            }
            if row
            else None
        )
        if row is None:
            row = DocumentPresentation(business=business, resource=resource, document_id=document_id)
        else:
            row.version += 1
        template_id = data["template_id"]
        template = (
            DocumentTemplate.objects.filter(business=business, resource=resource, pk=template_id).first()
            if template_id
            else None
        )
        if template_id and (template is None or (not template.is_active and row.template_id != template_id)):
            raise serializers.ValidationError(
                {"template_id": "Seleccione una plantilla activa del documento."}
            )
        row.template = template
        footer_ids = data["footer_ids"]
        if len(set(footer_ids)) != len(footer_ids):
            raise serializers.ValidationError({"footer_ids": "No repita pies de página."})
        existing = set(row.footers.values_list("footer_id", flat=True)) if before else set()
        footers = {
            footer.pk: footer
            for footer in DocumentFooter.objects.filter(
                business=business, resource=resource, pk__in=footer_ids
            )
        }
        if set(footers) != set(footer_ids) or any(
            not footer.is_active and key not in existing for key, footer in footers.items()
        ):
            raise serializers.ValidationError(
                {"footer_ids": "Seleccione pies de página activos del documento."}
            )
        row.full_clean()
        row.save()
        row.footers.all().delete()
        PresentationFooter.objects.bulk_create(
            [
                PresentationFooter(
                    business=business,
                    presentation=row,
                    footer=footers[key],
                    position=index,
                    resource=resource,
                )
                for index, key in enumerate(footer_ids, 1)
            ]
        )
        record_change(
            business=business,
            actor=actor,
            resource="document_templates",
            object_id=row.pk,
            version=row.version,
            action="updated",
            before=before,
            after={**model_snapshot(row), "footer_ids": [str(key) for key in footer_ids]},
        )
        return Response(output(business, resource, document_id))


class DocumentPDFView(APIView):
    access_module = staticmethod(PresentationView.access_module)


    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    def get(self, request: Request, business_id: UUID, resource: str, document_id: UUID) -> FileResponse:
        from io import BytesIO

        actor = cast(User, request.user)
        business = get_business(actor, business_id)
        document = document_for(business, actor, resource, document_id)
        response = FileResponse(
            BytesIO(render_pdf(business, resource, document)),
            as_attachment=True,
            filename=f"{resource}-{document_id}.pdf",
            content_type="application/pdf",
        )
        response["Cache-Control"] = "private, no-store"
        return response
