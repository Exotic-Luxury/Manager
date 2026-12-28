from datetime import timedelta
from typing import Any, cast
from uuid import UUID

from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field, extend_schema_view
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import record_change
from apps.businesses.access import get_business, lock_business, module_access, require_module, require_owner
from apps.businesses.models import Business
from apps.businesses.modules import MODULE_BY_CODE
from apps.common.catalog import validate_instance
from apps.common.catalog_api import TenantViewSet
from apps.common.concurrency import expected_version, require_version
from apps.common.filters import validate_query
from apps.common.json_contract import StrictSerializer
from apps.integrations.event_types import PUBLIC_EVENT_RESOURCES, PUBLIC_EVENT_TYPES
from apps.integrations.models import (
    DeliveryStatus,
    DomainEvent,
    WebhookAttempt,
    WebhookDelivery,
    WebhookSettings,
    WebhookSubscription,
    WorkerHeartbeat,
)
from apps.integrations.webhooks import encrypt_secret, resolve_endpoint
from apps.ledger.api import VERSION
from apps.users.authentication import new_token
from apps.users.models import ServiceCredential, User


def integration_business(request: Request, business_id: UUID, *, write: bool = False) -> Business:
    actor = cast(User, request.user)
    business = get_business(actor, business_id)
    require_module(actor, business, "integrations", write=write)
    require_owner(actor, business)
    return business


def readable_resources(actor: User, business: Business) -> set[str]:
    return {grant.code for grant in module_access(actor, business)}


def allowed_event_types(actor: User, business: Business) -> list[str]:
    resources = readable_resources(actor, business)
    return [event for event, resource in PUBLIC_EVENT_RESOURCES.items() if resource in resources]


def require_event_types(actor: User, business: Business, events: list[str]) -> None:
    if not set(events).issubset(allowed_event_types(actor, business)):
        raise PermissionDenied("No tiene autorización para todos los módulos de los eventos seleccionados.")


def safe_subscription(subscription: WebhookSubscription) -> dict[str, Any]:
    return {
        "id": str(subscription.pk),
        "name": subscription.name,
        "url": subscription.url,
        "event_types": subscription.event_types,
        "is_active": subscription.is_active,
        "version": subscription.version,
        "secret_updated_at": subscription.secret_updated_at.isoformat(),
    }


def audit_integration(
    *,
    business: Business,
    actor: User,
    object_id: UUID,
    version: int,
    kind: str,
    action: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> None:
    record_change(
        business=business,
        actor=actor,
        resource="integrations",
        object_id=object_id,
        version=version,
        action=action,
        before=before,
        after=after,
        event_type=f"{kind}_{action}",
        event_data={"id": str(object_id), "action": action},
    )


def verify_destination(value: str) -> str:
    try:
        resolve_endpoint(value)
    except OSError as exc:
        raise ValidationError("No se pudo resolver el destino autorizado.") from exc
    return value


class SubscriptionInput(StrictSerializer):
    name = serializers.CharField(max_length=128)
    url = serializers.URLField(max_length=2048)
    event_types = serializers.ListField(
        child=serializers.ChoiceField(choices=PUBLIC_EVENT_TYPES), allow_empty=False
    )
    is_active = serializers.BooleanField(default=True)

    def validate_url(self, value: str) -> str:
        return verify_destination(value)

    def validate_event_types(self, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValidationError("Los tipos de evento no pueden repetirse.")
        return value


class SecretInput(StrictSerializer):
    secret = serializers.CharField(min_length=24, max_length=96, write_only=True, trim_whitespace=False)


class SubscriptionCreateInput(SubscriptionInput):
    secret = serializers.CharField(min_length=24, max_length=96, write_only=True, trim_whitespace=False)


class SubscriptionSerializer(serializers.ModelSerializer):
    event_types = serializers.ListField(child=serializers.CharField())

    class Meta:
        model = WebhookSubscription
        fields = [
            "id",
            "name",
            "url",
            "event_types",
            "is_active",
            "version",
            "secret_updated_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class IntegrationViewSet(TenantViewSet):
    resource = "integrations"

    def business(self, *, write: bool = False) -> Business:
        business = super().business(write=write)
        require_owner(cast(User, self.request.user), business)
        return business

    def locked_business(self) -> Business:
        return lock_business(cast(User, self.request.user), self.business(write=True), self.resource)


@extend_schema_view(
    create=extend_schema(request=SubscriptionCreateInput, responses={201: SubscriptionSerializer}),
    update=extend_schema(request=SubscriptionInput, parameters=[VERSION], responses=SubscriptionSerializer),
    partial_update=extend_schema(
        request=SubscriptionInput, parameters=[VERSION], responses=SubscriptionSerializer
    ),
)
class SubscriptionViewSet(IntegrationViewSet, viewsets.ModelViewSet):
    queryset = WebhookSubscription.objects.all()
    serializer_class = SubscriptionSerializer
    http_method_names = ["get", "post", "patch", "put", "head", "options"]

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return queryset
        return queryset.filter(event_types__contained_by=allowed_event_types(cast(User, self.request.user), self.business()))

    def locked_subscription(self, business: Business, key: UUID, version: int) -> WebhookSubscription:
        subscription = get_object_or_404(
            WebhookSubscription.objects.select_for_update(),
            business=business, pk=key,
            event_types__contained_by=allowed_event_types(cast(User, self.request.user), business),
        )
        require_version(subscription.version, version)
        return subscription

    def output(self, subscription: WebhookSubscription, created: bool = False) -> Response:
        return Response(
            self.get_serializer(subscription).data,
            status=201 if created else 200,
            headers={"ETag": f'"{subscription.version}"'},
        )

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        self.business(write=True)
        serializer = SubscriptionCreateInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        data["secret"] = encrypt_secret(data["secret"])
        with transaction.atomic():
            business = self.locked_business()
            require_event_types(cast(User, request.user), business, data["event_types"])
            subscription = WebhookSubscription(business=business, **data)
            validate_instance(subscription)
            subscription.save()
            audit_integration(
                business=business,
                actor=cast(User, request.user),
                object_id=subscription.pk,
                version=subscription.version,
                kind="webhook_subscription",
                action="created",
                before=None,
                after=safe_subscription(subscription),
            )
        return self.output(subscription, True)

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.output(self.get_object())

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        self.business(write=True)
        serializer = SubscriptionInput(data=request.data, partial=kwargs.get("partial", False))
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            business = self.locked_business()
            subscription = self.locked_subscription(business, self.kwargs["pk"], expected_version(request))
            if "event_types" in serializer.validated_data:
                require_event_types(cast(User, request.user), business, serializer.validated_data["event_types"])
            before = safe_subscription(subscription)
            changed = {k: v for k, v in serializer.validated_data.items() if getattr(subscription, k) != v}
            if changed:
                for key, value in changed.items():
                    setattr(subscription, key, value)
                subscription.version += 1
                validate_instance(subscription)
                subscription.save()
                audit_integration(
                    business=business,
                    actor=cast(User, request.user),
                    object_id=subscription.pk,
                    version=subscription.version,
                    kind="webhook_subscription",
                    action="updated",
                    before=before,
                    after=safe_subscription(subscription),
                )
        return self.output(subscription)

    @extend_schema(request=SecretInput, responses=SubscriptionSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def rotate_secret(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        serializer = SecretInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            business = self.locked_business()
            subscription = self.locked_subscription(business, pk, expected_version(request))
            before = safe_subscription(subscription)
            subscription.secret = encrypt_secret(serializer.validated_data["secret"])
            subscription.secret_updated_at = timezone.now()
            subscription.version += 1
            subscription.save(update_fields=["secret", "secret_updated_at", "version", "updated_at"])
            audit_integration(
                business=business,
                actor=cast(User, request.user),
                object_id=subscription.pk,
                version=subscription.version,
                kind="webhook_subscription",
                action="secret_rotated",
                before=before,
                after=safe_subscription(subscription),
            )
        return self.output(subscription)


class WebhookAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookAttempt
        fields = ["attempt_number", "created_at", "finished_at", "duration_ms", "status_code", "error"]
        read_only_fields = fields


class DeliverySerializer(serializers.ModelSerializer):
    subscription_id = serializers.UUIDField()
    subscription_name = serializers.CharField(source="subscription.name")
    event_id = serializers.UUIDField()
    event_type = serializers.CharField(source="event.event_type")
    aggregate_id = serializers.UUIDField(source="event.aggregate_id")
    aggregate_version = serializers.IntegerField(source="event.aggregate_version")

    class Meta:
        model = WebhookDelivery
        fields = [
            "id",
            "version",
            "subscription_id",
            "subscription_name",
            "event_id",
            "event_type",
            "aggregate_id",
            "aggregate_version",
            "status",
            "attempts",
            "cycle_attempts",
            "available_at",
            "lease_until",
            "completed_at",
            "last_error",
            "created_at",
        ]
        read_only_fields = fields


class DeliveryDetailSerializer(DeliverySerializer):
    history = WebhookAttemptSerializer(many=True)
    event_data = serializers.JSONField(source="event.data")

    class Meta(DeliverySerializer.Meta):
        fields = [*DeliverySerializer.Meta.fields, "history", "event_data"]
        read_only_fields = fields


DELIVERY_FILTERS = [
    OpenApiParameter("status", str, enum=[s.value for s in DeliveryStatus]),
    OpenApiParameter("subscription_id", UUID),
    OpenApiParameter("event_type", str),
    OpenApiParameter("date_from", {"type": "string", "format": "date"}),
    OpenApiParameter("date_to", {"type": "string", "format": "date"}),
]


@extend_schema_view(
    list=extend_schema(parameters=DELIVERY_FILTERS),
    retrieve=extend_schema(responses=DeliveryDetailSerializer),
)
class DeliveryViewSet(IntegrationViewSet, viewsets.ReadOnlyModelViewSet):
    queryset = WebhookDelivery.objects.select_related("event", "subscription").order_by("-created_at", "-id")
    serializer_class = DeliverySerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        business = self.business()
        actor = cast(User, self.request.user)
        queryset = self.queryset.filter(
            event__business=business, subscription__business=business,
            event__resource__in=readable_resources(actor, business),
            subscription__event_types__contained_by=allowed_event_types(actor, business),
        )
        if self.action != "list":
            return queryset.prefetch_related("history")
        params = self.request.query_params
        validate_query(
            self.request,
            {"status", "subscription_id", "event_type", "date_from", "date_to", "page", "page_size"},
        )
        if "status" in params:
            queryset = queryset.filter(
                status=serializers.ChoiceField(choices=DeliveryStatus.choices).run_validation(
                    params["status"]
                )
            )
        if "subscription_id" in params:
            queryset = queryset.filter(
                subscription_id=serializers.UUIDField().run_validation(params["subscription_id"])
            )
        if "event_type" in params:
            queryset = queryset.filter(
                event__event_type=serializers.ChoiceField(choices=PUBLIC_EVENT_TYPES).run_validation(
                    params["event_type"]
                )
            )
        for field, lookup in (("date_from", "gte"), ("date_to", "lte")):
            if field in params:
                queryset = queryset.filter(
                    **{f"created_at__date__{lookup}": serializers.DateField().run_validation(params[field])}
                )
        return queryset

    def get_serializer_class(self):
        return DeliveryDetailSerializer if self.action == "retrieve" else DeliverySerializer

    @extend_schema(request=None, responses=DeliverySerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def retry(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        with transaction.atomic():
            business = self.locked_business()
            delivery = get_object_or_404(
                WebhookDelivery.objects.select_for_update(of=("self",)).select_related(
                    "subscription", "event"
                ),
                pk=pk,
                event__business=business,
                subscription__business=business,
                event__resource__in=readable_resources(cast(User, request.user), business),
                subscription__event_types__contained_by=allowed_event_types(cast(User, request.user), business),
            )
            require_version(delivery.version, expected_version(request))
            if (delivery.status != DeliveryStatus.FAILED or not delivery.subscription.is_active
                    or delivery.event.event_type not in delivery.subscription.event_types):
                raise ValidationError("Solo se pueden reenviar entregas fallidas de suscripciones activas.")
            before = {"status": delivery.status, "attempts": delivery.attempts, "version": delivery.version}
            delivery.status = DeliveryStatus.PENDING
            delivery.cycle_attempts = 0
            delivery.available_at = timezone.now()
            delivery.completed_at = None
            delivery.last_error = ""
            delivery.version += 1
            delivery.save()
            # One durable event per aggregate version. The audit shares that event.
            audit_integration(
                business=business,
                actor=cast(User, request.user),
                object_id=delivery.pk,
                version=delivery.version,
                kind="webhook_delivery",
                action="retried",
                before=before,
                after={"status": delivery.status, "attempts": delivery.attempts, "version": delivery.version},
            )
        return Response(DeliverySerializer(delivery).data, headers={"ETag": f'"{delivery.version}"'})


class DomainEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = DomainEvent
        fields = [
            "id",
            "event_type",
            "resource",
            "aggregate_id",
            "aggregate_version",
            "data",
            "created_at",
            "notified_at",
        ]
        read_only_fields = fields


@extend_schema_view(
    list=extend_schema(parameters=[OpenApiParameter("event_type", str), OpenApiParameter("resource", str)])
)
class EventViewSet(IntegrationViewSet, viewsets.ReadOnlyModelViewSet):
    queryset = DomainEvent.objects.order_by("-created_at", "-id")
    serializer_class = DomainEventSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return queryset
        actor = cast(User, self.request.user)
        permitted = readable_resources(actor, self.business())
        public = Q(pk__in=[])
        for event_type, resource in PUBLIC_EVENT_RESOURCES.items():
            if resource in permitted:
                public |= Q(event_type=event_type, resource=resource)
        queryset = queryset.filter(public)
        if self.action != "list":
            return queryset
        validate_query(self.request, {"event_type", "resource", "page", "page_size"})
        for field in ("event_type", "resource"):
            if field in self.request.query_params:
                queryset = queryset.filter(**{field: self.request.query_params[field]})
        return queryset


class WebhookSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookSettings
        fields = ["id", "delivery_paused", "version"]
        read_only_fields = fields


class SettingsInput(StrictSerializer):
    delivery_paused = serializers.BooleanField()


class WebhookSettingsView(APIView):
    access_module = "integrations"
    @extend_schema(responses=WebhookSettingsSerializer)
    def get(self, request: Request, business_id: UUID) -> Response:
        business = integration_business(request, business_id)
        record = WebhookSettings.objects.get(business=business)
        return Response(WebhookSettingsSerializer(record).data, headers={"ETag": f'"{record.version}"'})

    @extend_schema(request=SettingsInput, responses=WebhookSettingsSerializer, parameters=[VERSION])
    def patch(self, request: Request, business_id: UUID) -> Response:
        serializer = SettingsInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = cast(User, request.user)
        with transaction.atomic():
            business = lock_business(
                actor, integration_business(request, business_id, write=True), "integrations"
            )
            record = WebhookSettings.objects.select_for_update().get(business=business)
            require_version(record.version, expected_version(request))
            paused = serializer.validated_data["delivery_paused"]
            if record.delivery_paused != paused:
                before = {"delivery_paused": record.delivery_paused}
                record.delivery_paused = paused
                record.version += 1
                record.save()
                audit_integration(
                    business=business,
                    actor=actor,
                    object_id=record.pk,
                    version=record.version,
                    kind="webhook_settings",
                    action="updated",
                    before=before,
                    after={"delivery_paused": paused},
                )
        return Response(WebhookSettingsSerializer(record).data, headers={"ETag": f'"{record.version}"'})


class EventCatalogSerializer(serializers.Serializer):
    event_types = serializers.ListField(child=serializers.CharField())
    modules = serializers.ListField(child=serializers.CharField())


class EventCatalogView(APIView):
    access_module = "integrations"
    @extend_schema(responses=EventCatalogSerializer)
    def get(self, request: Request, business_id: UUID) -> Response:
        business = integration_business(request, business_id)
        modules = [
            grant.code
            for grant in module_access(cast(User, request.user), business)
            if not MODULE_BY_CODE[grant.code].owner_only and not MODULE_BY_CODE[grant.code].superuser_only
        ]
        return Response({"event_types": allowed_event_types(cast(User, request.user), business), "modules": modules})


class IntegrationMetricsSerializer(serializers.Serializer):
    pending = serializers.IntegerField()
    processing = serializers.IntegerField()
    succeeded = serializers.IntegerField()
    failed = serializers.IntegerField()
    events_waiting_notification = serializers.IntegerField()
    oldest_pending_seconds = serializers.IntegerField(allow_null=True)
    worker_alive = serializers.BooleanField()
    deliveries_paused = serializers.BooleanField()


class IntegrationMetricsView(APIView):
    access_module = "integrations"
    @extend_schema(responses=IntegrationMetricsSerializer)
    def get(self, request: Request, business_id: UUID) -> Response:
        business = integration_business(request, business_id)
        now = timezone.now()
        actor = cast(User, request.user)
        resources = readable_resources(actor, business)
        deliveries = WebhookDelivery.objects.filter(
            event__business=business, subscription__business=business,
            event__resource__in=resources,
            subscription__event_types__contained_by=allowed_event_types(actor, business),
        )
        counts = {
            row["status"]: row["count"] for row in deliveries.values("status").annotate(count=Count("id"))
        }
        oldest = (
            deliveries.filter(status__in=[DeliveryStatus.PENDING, DeliveryStatus.PROCESSING])
            .order_by("created_at")
            .values_list("created_at", flat=True)
            .first()
        )
        return Response(
            {
                "pending": counts.get("pending", 0),
                "processing": counts.get("processing", 0),
                "succeeded": counts.get("succeeded", 0),
                "failed": counts.get("failed", 0),
                "events_waiting_notification": DomainEvent.objects.filter(
                    business=business, notified_at__isnull=True, resource__in=resources,
                ).count(),
                "oldest_pending_seconds": max(0, int((now - oldest).total_seconds())) if oldest else None,
                "worker_alive": WorkerHeartbeat.objects.filter(
                    stopped_at__isnull=True, last_seen_at__gte=now - timedelta(seconds=120)
                ).exists(),
                "deliveries_paused": WebhookSettings.objects.get(business=business).delivery_paused,
            }
        )


class ScopeInput(StrictSerializer):
    module = serializers.CharField(max_length=64)
    can_write = serializers.BooleanField(default=False)


class CredentialInput(StrictSerializer):
    name = serializers.CharField(max_length=128)
    scopes = ScopeInput(many=True, allow_empty=False)
    expires_at = serializers.DateTimeField(required=False)

    def validate_expires_at(self, value):
        if value <= timezone.now():
            raise ValidationError("El vencimiento debe estar en el futuro.")
        return value


class CredentialSerializer(serializers.ModelSerializer):
    scopes = serializers.SerializerMethodField()

    @extend_schema_field(ScopeInput(many=True))
    def get_scopes(self, obj: ServiceCredential) -> list[dict[str, Any]]:
        return [{"module": module, "can_write": enabled} for module, enabled in sorted(obj.scopes.items())]

    class Meta:
        model = ServiceCredential
        fields = ["id", "name", "scopes", "version", "expires_at", "revoked_at", "last_used_at", "created_at"]
        read_only_fields = fields


class CredentialSecretSerializer(CredentialSerializer):
    token = serializers.CharField()

    class Meta(CredentialSerializer.Meta):
        fields = [*CredentialSerializer.Meta.fields, "token"]


def credential_snapshot(credential: ServiceCredential) -> dict[str, Any]:
    return {
        "id": str(credential.pk),
        "name": credential.name,
        "scopes": credential.scopes,
        "expires_at": credential.expires_at.isoformat(),
        "revoked_at": credential.revoked_at.isoformat() if credential.revoked_at else None,
        "version": credential.version,
        "user_id": str(credential.user_id),
    }


def validate_scopes(actor: User, business: Business, scopes: list[dict[str, Any]]) -> dict[str, bool]:
    available = {g.code: g for g in module_access(actor, business)
                 if not MODULE_BY_CODE[g.code].owner_only and not MODULE_BY_CODE[g.code].superuser_only}
    result = {}
    for scope in scopes:
        module, write = scope["module"], scope["can_write"]
        if module in result or module not in available or (write and not available[module].can_edit):
            raise ValidationError({"scopes": "Permiso duplicado o no autorizado."})
        result[module] = write
    return result


@extend_schema_view(
    create=extend_schema(request=CredentialInput, responses={201: CredentialSecretSerializer})
)
class CredentialViewSet(IntegrationViewSet, viewsets.ReadOnlyModelViewSet):
    queryset = ServiceCredential.objects.all()
    serializer_class = CredentialSerializer

    def visible_credentials(self, business: Business):
        allowed = readable_resources(cast(User, self.request.user), business)
        hidden = set(MODULE_BY_CODE) - allowed
        return self.queryset.filter(business=business).exclude(scopes__has_any_keys=list(hidden))

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return self.queryset.none()
        return self.visible_credentials(self.business())

    def locked_credential(self, business: Business, key: UUID, version: int) -> ServiceCredential:
        credential = get_object_or_404(self.visible_credentials(business).select_for_update(), pk=key)
        require_version(credential.version, version)
        return credential

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = CredentialInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        actor = cast(User, request.user)
        with transaction.atomic():
            business = self.locked_business()
            data = serializer.validated_data
            credential = ServiceCredential(
                business=business,
                user=actor,
                name=data["name"],
                scopes=validate_scopes(actor, business, data["scopes"]),
                expires_at=data.get("expires_at", timezone.now() + timedelta(days=90)),
            )
            token = new_token(credential)
            validate_instance(credential)
            credential.save()
            audit_integration(
                business=business,
                actor=actor,
                object_id=credential.pk,
                version=credential.version,
                kind="service_credential",
                action="created",
                before=None,
                after=credential_snapshot(credential),
            )
        return Response({**CredentialSerializer(credential).data, "token": token}, status=201)

    @extend_schema(request=None, responses=CredentialSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def revoke(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        with transaction.atomic():
            business = self.locked_business()
            credential = self.locked_credential(business, pk, expected_version(request))
            if not credential.revoked_at:
                before = credential_snapshot(credential)
                credential.revoked_at = timezone.now()
                credential.version += 1
                credential.save()
                audit_integration(
                    business=business,
                    actor=cast(User, request.user),
                    object_id=credential.pk,
                    version=credential.version,
                    kind="service_credential",
                    action="revoked",
                    before=before,
                    after=credential_snapshot(credential),
                )
        return Response(CredentialSerializer(credential).data)

    @extend_schema(request=None, responses=CredentialSecretSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def rotate(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        actor = cast(User, request.user)
        with transaction.atomic():
            business = self.locked_business()
            credential = self.locked_credential(business, pk, expected_version(request))
            if credential.revoked_at or credential.expires_at <= timezone.now():
                raise ValidationError("Cree una nueva credencial para sustituir una revocada o caducada.")
            validate_scopes(
                actor, business, [{"module": k, "can_write": v} for k, v in credential.scopes.items()]
            )
            before = credential_snapshot(credential)
            token = new_token(credential)
            credential.user = actor
            credential.version += 1
            credential.save()
            audit_integration(
                business=business,
                actor=actor,
                object_id=credential.pk,
                version=credential.version,
                kind="service_credential",
                action="rotated",
                before=before,
                after=credential_snapshot(credential),
            )
        return Response({**CredentialSerializer(credential).data, "token": token})
