from typing import Any, cast

from django.apps import apps
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.businesses.access import module_access, require_module
from apps.common.catalog import create_record
from apps.common.catalog_api import CatalogViewSet
from apps.common.json_contract import StrictModelSerializer
from apps.common.related_labels import populate_related_labels
from apps.recurring_transactions.models import RecurringOccurrence, RecurringSchedule
from apps.recurring_transactions.services import TARGETS, generate_one
from apps.users.models import User


class ScheduleListSerializer(serializers.ListSerializer):
    def to_representation(self, data):
        records = list(data.all() if hasattr(data, "all") else data)
        populate_related_labels(records, TARGETS, "template_id", ("reference", "description"))
        return super().to_representation(records)


class ScheduleSerializer(StrictModelSerializer):
    resource = serializers.ChoiceField(choices=tuple(TARGETS))
    template_name = serializers.SerializerMethodField()

    def get_template_name(self, obj: RecurringSchedule) -> str:
        if hasattr(obj, "_related_label"):
            return obj._related_label
        template = (
            apps.get_model(TARGETS[obj.resource])
            ._default_manager.filter(business_id=obj.business_id, pk=obj.template_id)
            .first()
        )
        return str(
            getattr(template, "reference", "") or getattr(template, "description", "") or obj.template_id
        )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        view = self.context["view"]
        business = view.business(write=True)
        actor = cast(User, view.request.user)
        resource = attrs.get("resource", getattr(self.instance, "resource", None))
        template_id = attrs.get("template_id", getattr(self.instance, "template_id", None))
        if not isinstance(resource, str) or resource not in TARGETS:
            raise serializers.ValidationError("Seleccione un módulo compatible.")
        require_module(actor, business, resource, write=True)
        if (
            not apps.get_model(TARGETS[resource])
            ._default_manager.filter(business=business, pk=template_id)
            .exists()
        ):
            raise serializers.ValidationError("Seleccione una plantilla de la empresa.")
        if (
            self.instance
            and self.instance.occurrences.exists()
            and (resource != self.instance.resource or template_id != self.instance.template_id)
        ):
            raise serializers.ValidationError("La plantilla de una serie generada es inmutable.")
        return attrs

    class Meta:
        model = RecurringSchedule
        list_serializer_class = ScheduleListSerializer
        fields = [
            "id",
            "name",
            "resource",
            "template_id",
            "template_name",
            "frequency",
            "interval",
            "anchor_day",
            "next_date",
            "end_date",
            "is_active",
            "last_error",
            "retry_after",
            "version",
        ]
        read_only_fields = ["id", "anchor_day", "template_name", "last_error", "retry_after", "version"]


class OccurrenceOutput(serializers.ModelSerializer):
    class Meta:
        model = RecurringOccurrence
        fields = ["id", "scheduled_date", "resource", "document_id", "created_at"]
        read_only_fields = fields


class ScheduleViewSet(CatalogViewSet):
    queryset = RecurringSchedule.objects.all()
    serializer_class = ScheduleSerializer
    resource = "recurring_transactions"

    def get_queryset(self):
        rows = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return rows
        permitted = [grant.code for grant in module_access(cast(User, self.request.user), self.business())]
        return rows.filter(resource__in=permitted)

    def create(self, request, *args, **kwargs):
        actor = cast(User, request.user)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        data["created_by"] = actor
        data["anchor_day"] = data["next_date"].day
        schedule = create_record(
            RecurringSchedule,
            actor=actor,
            business=self.business(write=True),
            resource=self.resource,
            data=data,
        )
        return Response(
            self.get_serializer(schedule).data, status=201, headers={"ETag": f'"{schedule.version}"'}
        )

    @extend_schema(responses=OccurrenceOutput(many=True))
    @action(detail=True, methods=["get"])
    def occurrences(self, request, **kwargs):
        schedule = self.get_object()
        require_module(cast(User, request.user), schedule.business, schedule.resource)
        return Response(OccurrenceOutput(schedule.occurrences.all()[:100], many=True).data)

    @extend_schema(request=None, responses=OccurrenceOutput)
    @action(detail=True, methods=["post"])
    def generate(self, request, **kwargs):
        schedule = self.get_object()
        self.business(write=True)
        require_module(cast(User, request.user), schedule.business, schedule.resource, write=True)
        occurrence = generate_one(schedule.pk, timezone.localdate())
        if occurrence is None:
            raise serializers.ValidationError(
                "La serie no tiene una ocurrencia pendiente en la fecha actual."
            )
        return Response(OccurrenceOutput(occurrence).data, status=201)
