from typing import cast

from django.db.models import Q
from rest_framework import serializers, viewsets

from apps.audit.models import AuditEntry
from apps.businesses.access import module_access
from apps.businesses.modules import MODULE_BY_CODE
from apps.common.catalog_api import TenantViewSet
from apps.integrations.event_types import PUBLIC_EVENT_RESOURCES
from apps.support.models import SupportRequest
from apps.users.models import User


class AuditSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.username", allow_null=True)
    service_credential_id = serializers.UUIDField(allow_null=True)
    legacy_timestamp_ticks = serializers.CharField(allow_null=True, read_only=True)

    class Meta:
        model = AuditEntry
        fields = [
            "id",
            "actor_name",
            "service_credential_id",
            "legacy_actor",
            "legacy_commit_id",
            "legacy_change_id",
            "legacy_timestamp_ticks",
            "action",
            "resource",
            "object_id",
            "before",
            "after",
            "created_at",
        ]
        read_only_fields = fields


class AuditViewSet(TenantViewSet, viewsets.ReadOnlyModelViewSet):
    queryset = AuditEntry.objects.select_related("actor")
    serializer_class = AuditSerializer
    resource = "audit"

    def get_queryset(self):
        queryset = super().get_queryset()
        if not getattr(self, "swagger_fake_view", False):
            actor = cast(User, self.request.user)
            business = self.business()
            grants = {grant.code: grant for grant in module_access(actor, business)}
            codes = set(grants)
            queryset = queryset.filter(resource__in=codes)
            if "support" in grants and not grants["support"].can_administer:
                own = SupportRequest.objects.filter(business=business, reporter=actor).values("pk")
                queryset = queryset.filter(~Q(resource="support") | Q(object_id__in=own))

            # A snapshot may refer to a second module. Check both versions so
            # moving a record between modules cannot expose its earlier contents.
            for snapshot in ("before", "after"):
                present = Q(**{f"{snapshot}__isnull": False})
                for resource, field in (
                    ("folders", "resource"),
                    ("recurring_transactions", "resource"),
                    ("emails", "document_resource"),
                    ("attachments", "document_resource"),
                ):
                    allowed = codes
                    if resource == "emails" and grants.get("emails") and grants["emails"].can_administer:
                        allowed = codes | {""}
                    condition = Q(**{f"{snapshot}__{field}__in": allowed})
                    if resource in {"folders", "recurring_transactions"}:
                        condition |= ~Q(**{f"{snapshot}__has_key": field})
                    queryset = queryset.filter(~Q(resource=resource) | ~present | condition)
                queryset = queryset.filter(
                    ~Q(resource="document_templates")
                    | ~present
                    | ~Q(**{f"{snapshot}__has_key": "document_id"})
                    | Q(**{f"{snapshot}__resource__in": codes})
                )
                event_types = [
                    event for event, resource in PUBLIC_EVENT_RESOURCES.items() if resource in codes
                ]
                hidden = list(MODULE_BY_CODE.keys() - codes)
                queryset = queryset.filter(
                    ~Q(resource="integrations")
                    | ~present
                    | (
                        (
                            ~Q(**{f"{snapshot}__has_key": "event_types"})
                            | Q(**{f"{snapshot}__event_types__contained_by": event_types})
                        )
                        & ~Q(**{f"{snapshot}__scopes__has_any_keys": hidden})
                    )
                )
            if "customers" not in codes:
                queryset = queryset.exclude(resource="customer_portals")
        return queryset
