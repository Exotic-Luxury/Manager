from typing import Any, cast

from django.db.models import QuerySet
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers, status, viewsets
from rest_framework.request import Request
from rest_framework.response import Response

from apps.businesses.access import get_business, require_module
from apps.businesses.models import Business
from apps.common.catalog import create_record, delete_record, update_record
from apps.common.concurrency import expected_version
from apps.common.filters import exact_value, validate_query
from apps.common.models import VersionedRecord
from apps.users.models import User


class TenantRelatedField(serializers.PrimaryKeyRelatedField):
    def get_queryset(self) -> QuerySet | None:
        queryset = super().get_queryset()
        if queryset is None:
            return None
        view = self.context.get("view")
        business_id = getattr(view, "kwargs", {}).get("business_id")
        if business_id is None or getattr(view, "swagger_fake_view", False):
            return queryset.none()
        return queryset.filter(business_id=business_id)


class TenantViewSet(viewsets.GenericViewSet):
    lookup_value_converter = "uuid"
    resource: str
    read_actions: tuple[str, ...] = ()

    def business(self, *, write: bool = False) -> Business:
        business = getattr(self, "_authorized_business", None)
        if business is None:
            business = get_business(cast(User, self.request.user), self.kwargs["business_id"])
        if getattr(self, "_authorized_business", None) is None or (write and not getattr(self, "_authorized_write", False)):
            require_module(cast(User, self.request.user), business, self.resource, write=write)
            self._authorized_business = business
            self._authorized_write = write
        return business

    def get_queryset(self) -> QuerySet:
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return queryset.none()
        return queryset.filter(business=self.business())


@extend_schema_view(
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
class CatalogViewSet(TenantViewSet, viewsets.ModelViewSet):
    exact_fields: tuple[str, ...] = ()

    def get_queryset(self) -> QuerySet:
        queryset = super().get_queryset()
        if not getattr(self, "swagger_fake_view", False) and self.action == "list":
            validate_query(self.request, {*self.exact_fields, "page", "page_size"})
            for field in self.exact_fields:
                if field in self.request.query_params:
                    value = exact_value(self.request, field)
                    if field.endswith("_id"):
                        value = str(serializers.UUIDField().run_validation(value))
                    queryset = queryset.filter(**{f"{field}__exact": value})
        return queryset

    def catalog_model(self) -> type[VersionedRecord]:
        return cast(type[VersionedRecord], self.get_queryset().model)

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.business(write=True)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = create_record(
            self.catalog_model(),
            actor=cast(User, request.user),
            business=business,
            resource=self.resource,
            data=serializer.validated_data,
        )
        record = self.get_queryset().get(pk=record.pk)
        return Response(
            self.get_serializer(record).data,
            status=status.HTTP_201_CREATED,
            headers={"ETag": f'"{record.version}"'},
        )

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        record = self.get_object()
        return Response(self.get_serializer(record).data, headers={"ETag": f'"{record.version}"'})

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.business(write=True)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=kwargs.get("partial", False))
        serializer.is_valid(raise_exception=True)
        record = update_record(
            self.catalog_model(),
            actor=cast(User, request.user),
            business=business,
            resource=self.resource,
            record_id=instance.pk,
            version=expected_version(request),
            data=serializer.validated_data,
        )
        record = self.get_queryset().get(pk=record.pk)
        return Response(self.get_serializer(record).data, headers={"ETag": f'"{record.version}"'})

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.business(write=True)
        record = self.get_object()
        delete_record(
            self.catalog_model(),
            actor=cast(User, request.user),
            business=business,
            resource=self.resource,
            record_id=record.pk,
            version=expected_version(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
