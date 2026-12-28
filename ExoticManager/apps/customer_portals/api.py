import hashlib
import secrets
from typing import Any, cast
from uuid import UUID

from django.db import transaction
from django.http import FileResponse, Http404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import record_change
from apps.businesses.access import lock_business, module_access, require_module, require_owner
from apps.businesses.models import Business
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField, TenantViewSet
from apps.common.concurrency import expected_version, require_version
from apps.common.document_services import invoice_balance
from apps.common.json_contract import StrictModelSerializer, StrictSerializer
from apps.credit_notes.models import CreditNote
from apps.customer_portals.models import CustomerPortal, PortalAccessGrant
from apps.customers.models import Customer
from apps.delivery_notes.models import DeliveryNote
from apps.document_templates.rendering import render_pdf
from apps.ledger.api import VERSION
from apps.receipts.models import Receipt
from apps.sales_invoices.models import SalesInvoice
from apps.sales_orders.models import SalesOrder
from apps.sales_quotes.models import SalesQuote
from apps.users.models import User
from apps.users.rate_limit import clear_login_failures, reserve_login

PORTAL_DOCUMENTS: dict[str, tuple[type[Any], str, str]] = {
    "sales_quotes": (SalesQuote, "issued", "show_quotes"),
    "sales_orders": (SalesOrder, "issued", "show_orders"),
    "sales_invoices": (SalesInvoice, "posted", "show_invoices"),
    "receipts": (Receipt, "posted", "show_receipts"),
    "credit_notes": (CreditNote, "posted", "show_credit_notes"),
    "delivery_notes": (DeliveryNote, "posted", "show_delivery_notes"),
}


def portal_resources(actor: User, business: Business) -> set[str]:
    codes = {grant.code for grant in module_access(actor, business)}
    if not {"customers", "customer_portals"}.issubset(codes):
        return set()
    return codes


def require_visibility(actor: User, business: Business, flags: dict[str, bool]) -> None:
    for resource, (_, _, flag) in PORTAL_DOCUMENTS.items():
        if flags[flag]:
            require_module(actor, business, resource)


class CustomerPortalAccess(TenantViewSet):
    def business(self, *, write: bool = False) -> Business:
        business = super().business(write=write)
        actor = cast(User, self.request.user)
        require_module(actor, business, "customers")
        require_owner(actor, business)
        return business


class PortalSerializer(StrictModelSerializer):
    customer_id = TenantRelatedField(source="customer", queryset=Customer.objects.all())
    customer_name = serializers.CharField(source="customer.name", read_only=True)

    def validate_customer_id(self, value):
        if self.instance is not None and self.instance.customer_id != value.pk:
            raise serializers.ValidationError("El cliente de un portal existente no puede cambiarse.")
        return value

    def validate(self, attrs):
        if attrs.get("is_active", getattr(self.instance, "is_active", True)):
            view = self.context["view"]
            flags = {
                flag: attrs.get(flag, getattr(self.instance, flag, True))
                for _, _, flag in PORTAL_DOCUMENTS.values()
            }
            require_visibility(cast(User, view.request.user), view.business(), flags)
        return attrs

    class Meta:
        model = CustomerPortal
        fields = [
            "id",
            "customer_id",
            "customer_name",
            "is_active",
            "show_quotes",
            "show_orders",
            "show_invoices",
            "show_receipts",
            "show_credit_notes",
            "show_delivery_notes",
            "version",
        ]
        read_only_fields = ["id", "version", "customer_name"]


class CustomerPortalViewSet(CustomerPortalAccess, CatalogViewSet):
    queryset = CustomerPortal.objects.select_related("customer").order_by("customer__name", "id")
    serializer_class = PortalSerializer
    resource = "customer_portals"


class GrantInput(StrictSerializer):
    portal_id = TenantRelatedField(source="portal", queryset=CustomerPortal.objects.all())
    label = serializers.CharField(max_length=100)  # type: ignore[assignment]
    expires_at = serializers.DateTimeField()

    def validate_expires_at(self, value):
        if value <= timezone.now():
            raise serializers.ValidationError("La fecha de vencimiento debe ser futura.")
        return value


class GrantOutput(serializers.ModelSerializer):
    portal_id = serializers.UUIDField()
    customer_name = serializers.CharField(source="portal.customer.name")

    class Meta:
        model = PortalAccessGrant
        fields = [
            "id",
            "portal_id",
            "customer_name",
            "label",
            "expires_at",
            "revoked_at",
            "last_used_at",
            "version",
        ]
        read_only_fields = fields


class IssuedGrant(GrantOutput):
    access_url = serializers.CharField()

    class Meta(GrantOutput.Meta):
        fields = [*GrantOutput.Meta.fields, "access_url"]
        read_only_fields = fields


@extend_schema_view(create=extend_schema(request=GrantInput, responses={201: IssuedGrant}))
class PortalGrantViewSet(CustomerPortalAccess, viewsets.ReadOnlyModelViewSet):
    queryset = PortalAccessGrant.objects.select_related("portal__customer").order_by("-created_at","id")
    serializer_class = GrantOutput
    resource = "customer_portals"

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        actor = cast(User, request.user)
        business = lock_business(actor, self.business(write=True), self.resource)
        serializer = GrantInput(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        require_module(actor, business, "customers")
        require_owner(actor, business)
        portal = serializer.validated_data["portal"]
        if not portal.is_active or not portal.customer.is_active:
            raise serializers.ValidationError("El portal y el cliente deben estar activos.")
        require_visibility(actor, business, {
            flag: getattr(portal, flag) for _, _, flag in PORTAL_DOCUMENTS.values()
        })
        token = secrets.token_urlsafe(32)
        grant = PortalAccessGrant.objects.create(
            business=business,
            issued_by=actor,
            token_digest=hashlib.sha256(token.encode()).hexdigest(),
            **serializer.validated_data,
        )
        record_change(
            business=business,
            actor=actor,
            resource=self.resource,
            object_id=grant.pk,
            version=grant.version,
            action="access_granted",
            before=None,
            after={
                "portal_id": str(portal.pk),
                "label": grant.label,
                "expires_at": grant.expires_at.isoformat(),
            },
        )
        return Response(
            {**GrantOutput(grant).data, "access_url": f"/portal/{portal.pk}#token={token}"},
            status=201,
            headers={"Cache-Control": "no-store", "ETag": f'"{grant.version}"'},
        )

    @extend_schema(request=None, responses=GrantOutput, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def revoke(self, request, **kwargs):
        actor = cast(User, request.user)
        business = lock_business(actor, self.business(write=True), self.resource)
        grant = PortalAccessGrant.objects.select_for_update().get(pk=self.get_object().pk, business=business)
        require_version(grant.version, expected_version(request))
        if grant.revoked_at is None:
            grant.revoked_at = timezone.now()
            grant.version += 1
            grant.save(update_fields=["revoked_at", "version", "updated_at"])
            record_change(
                business=business,
                actor=actor,
                resource=self.resource,
                object_id=grant.pk,
                version=grant.version,
                action="access_revoked",
                before=None,
                after={"revoked_at": grant.revoked_at.isoformat()},
            )
        return Response(GrantOutput(grant).data, headers={"ETag": f'"{grant.version}"'})


class PortalLogin(StrictSerializer):
    token = serializers.CharField(max_length=128, trim_whitespace=False)


class PortalSessionOutput(serializers.Serializer):
    authenticated = serializers.BooleanField()


class PortalDocumentOutput(serializers.Serializer):
    id = serializers.UUIDField()
    resource = serializers.CharField()
    reference = serializers.CharField()
    document_date = serializers.DateField(allow_null=True)
    total = serializers.CharField(allow_null=True)
    outstanding = serializers.CharField(allow_null=True)
    currency_code = serializers.CharField()
    status = serializers.CharField()


class PortalOutput(serializers.Serializer):
    business_name = serializers.CharField()
    customer_name = serializers.CharField()
    documents = PortalDocumentOutput(many=True)


def active_grants(portal_id: UUID):
    return PortalAccessGrant.objects.filter(
        portal_id=portal_id,
        portal__is_active=True,
        portal__customer__is_active=True,
        business__is_active=True,
        business__migration_status="active",
        revoked_at__isnull=True,
        expires_at__gt=timezone.now(),
        issued_by__is_active=True,
    ).select_related("portal__customer", "business", "issued_by")


def grant_resources(grant: PortalAccessGrant) -> set[str]:
    return portal_resources(grant.issued_by, grant.business)


def portal_grant(request, portal_id: UUID) -> PortalAccessGrant:
    key = request.session.get("portal_grant_id")
    if key:
        grant = active_grants(portal_id).filter(pk=key).first()
        if grant and grant_resources(grant):
            return grant
    raise Http404


@method_decorator(csrf_protect, name="dispatch")
class PortalSessionView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=PortalLogin, responses=PortalSessionOutput)
    def post(self, request, portal_id: UUID):
        serializer = PortalLogin(data=request.data)
        serializer.is_valid(raise_exception=True)
        identity = f"portal:{portal_id}"
        reserve_login(request, identity)
        digest = hashlib.sha256(serializer.validated_data["token"].encode()).hexdigest()
        grant = active_grants(portal_id).filter(token_digest=digest).first()
        if grant is None or not grant_resources(grant):
            raise Http404
        clear_login_failures(request, identity)
        request.session.cycle_key()
        request.session["portal_grant_id"] = str(grant.pk)
        PortalAccessGrant.objects.filter(pk=grant.pk).update(last_used_at=timezone.now())
        return Response({"authenticated": True}, headers={"Cache-Control": "no-store"})

    @extend_schema(responses=PortalSessionOutput)
    def delete(self, request, portal_id: UUID):
        request.session.pop("portal_grant_id", None)
        return Response({"authenticated": False}, headers={"Cache-Control": "no-store"})


class PortalPublicView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses=PortalOutput)
    def get(self, request, portal_id: UUID):
        grant = portal_grant(request, portal_id)
        portal = grant.portal
        documents = []
        resources = grant_resources(grant)
        for resource, (model, status, flag) in PORTAL_DOCUMENTS.items():
            if resource not in resources or not getattr(portal, flag):
                continue
            for doc in model._default_manager.filter(
                business=grant.business, party=portal.customer, status=status
            ).order_by("-document_date", "reference"):
                outstanding = invoice_balance(doc)[0] if resource == "sales_invoices" else None
                documents.append(
                    {
                        "id": str(doc.pk),
                        "resource": resource,
                        "reference": doc.reference,
                        "document_date": doc.document_date,
                        "total": str(doc.total) if hasattr(doc, "total") else None,
                        "outstanding": str(outstanding) if outstanding is not None else None,
                        "currency_code": doc.currency.currency_id
                        if getattr(doc, "currency", None)
                        else grant.business.currency_code,
                        "status": doc.status,
                    }
                )
        return Response(
            PortalOutput(
                {
                    "business_name": grant.business.name,
                    "customer_name": portal.customer.name,
                    "documents": documents,
                }
            ).data,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )


class PortalDocumentView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses={(200, "application/pdf"): bytes})
    def get(self, request, portal_id: UUID, resource: str, document_id: UUID):
        grant = portal_grant(request, portal_id)
        if resource not in PORTAL_DOCUMENTS or resource not in grant_resources(grant):
            raise Http404
        model, status, flag = PORTAL_DOCUMENTS[resource]
        if not getattr(grant.portal, flag):
            raise Http404
        document = model._default_manager.filter(
            business=grant.business, party=grant.portal.customer, status=status, pk=document_id
        ).first()
        if document is None:
            raise Http404
        from io import BytesIO

        return FileResponse(
            BytesIO(render_pdf(grant.business, resource, document)),
            as_attachment=True,
            filename=f"{resource}-{document.pk}.pdf",
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
