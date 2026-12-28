import hashlib
import json
from typing import Any, cast

from django.db import transaction
from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers, status, viewsets
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from apps.audit.services import json_value
from apps.businesses.access import lock_business
from apps.common.catalog_api import TenantRelatedField, TenantViewSet
from apps.common.concurrency import expected_version
from apps.common.filters import exact_value, validate_query
from apps.common.json_contract import StrictModelSerializer
from apps.common.pagination import IndexedCatalogPagination
from apps.currencies.models import BusinessCurrency
from apps.customers.models import Customer, CustomerCreateRequest
from apps.customers.services import create_locked_customer, delete_customer, update_customer
from apps.divisions.models import Division
from apps.ledger.models import Account
from apps.users.models import User


class CustomerSerializer(StrictModelSerializer):
    currency_id = TenantRelatedField(
        source="currency", queryset=BusinessCurrency.objects.all(), allow_null=True, required=False
    )
    control_account_id = TenantRelatedField(
        source="control_account", queryset=Account.objects.all(), allow_null=True, required=False
    )
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )
    code = serializers.CharField(max_length=255, trim_whitespace=False, allow_blank=True, required=False)

    class Meta:
        model = Customer
        fields = [
            "id",
            "name",
            "code",
            "email",
            "phone",
            "billing_address",
            "is_active",
            "currency_id",
            "control_account_id",
            "division_id",
            "tax_identifier",
            "payment_terms_days",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "version", "created_at", "updated_at"]


class IdempotencyConflict(APIException):
    status_code = 409
    default_code = "idempotency_conflict"
    default_detail = "La clave de idempotencia ya se utilizó con otros datos."


@extend_schema_view(
    list=extend_schema(
        parameters=[OpenApiParameter("code", str, description="Coincidencia exacta y sensible a mayúsculas.")]
    ),
    create=extend_schema(parameters=[OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER)]),
    update=extend_schema(
        parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)]
    ),
    partial_update=extend_schema(
        parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)]
    ),
    destroy=extend_schema(
        parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)]
    ),
)
class CustomerViewSet(TenantViewSet, viewsets.ModelViewSet):
    pagination_class = IndexedCatalogPagination
    resource = "customers"
    serializer_class = CustomerSerializer

    def get_queryset(self) -> QuerySet[Customer]:
        if getattr(self, "swagger_fake_view", False):
            return Customer.objects.none()
        queryset = Customer.objects.filter(business=self.business())
        if self.action == "list":
            validate_query(self.request, {"code", "page", "page_size"})
            if "code" in self.request.query_params:
                queryset = queryset.filter(code__exact=exact_value(self.request, "code"))
        return queryset

    @transaction.atomic
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.business(write=True)
        actor = cast(User, request.user)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key = request.headers.get("Idempotency-Key")
        if key is not None:
            if not key or len(key) > 128 or not key.isascii() or not key.isprintable():
                raise ValidationError("Cabecera Idempotency-Key inválida.")
            request_hash = hashlib.sha256(
                json.dumps(json_value(serializer.validated_data), sort_keys=True).encode()
            ).hexdigest()
        business = lock_business(actor, business, "customers")
        receipt = None
        if key is not None:
            receipt = CustomerCreateRequest.objects.select_for_update().filter(
                business=business, actor=actor, key=key
            ).first()
            if receipt is None:
                receipt = CustomerCreateRequest.objects.create(
                    business=business, actor=actor, key=key, request_hash=request_hash
                )
            if receipt.request_hash != request_hash:
                raise IdempotencyConflict
            if receipt.response is not None:
                return Response(
                    receipt.response,
                    status=status.HTTP_201_CREATED,
                    headers={"ETag": f'"{receipt.response["version"]}"'},
                )
        customer = create_locked_customer(business=business, actor=actor, data=serializer.validated_data)
        response_data = dict(self.get_serializer(customer).data)
        if receipt is not None:
            receipt.response = response_data
            receipt.save(update_fields=["response", "updated_at"])
        return Response(
            response_data, status=status.HTTP_201_CREATED, headers={"ETag": f'"{customer.version}"'}
        )

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        customer = self.get_object()
        return Response(self.get_serializer(customer).data, headers={"ETag": f'"{customer.version}"'})

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.business(write=True)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=kwargs.get("partial", False))
        serializer.is_valid(raise_exception=True)
        customer = update_customer(
            business=business,
            actor=cast(User, request.user),
            customer_id=instance.pk,
            version=expected_version(request),
            data=serializer.validated_data,
        )
        return Response(self.get_serializer(customer).data, headers={"ETag": f'"{customer.version}"'})

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.business(write=True)
        instance = self.get_object()
        delete_customer(
            business=business,
            actor=cast(User, request.user),
            customer_id=instance.pk,
            version=expected_version(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
