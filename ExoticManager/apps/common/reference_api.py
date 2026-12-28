from typing import cast

from django.db.models import QuerySet
from rest_framework import viewsets

from apps.businesses.access import get_business, require_module
from apps.common.filters import exact_value, validate_query
from apps.users.models import User


class ExactReadViewSet(viewsets.ReadOnlyModelViewSet):
    lookup_value_converter = "uuid"
    resource: str
    exact_field: str

    def get_queryset(self) -> QuerySet:
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return queryset.none()
        user = cast(User, self.request.user)
        business = get_business(user, self.kwargs["business_id"])
        require_module(user, business, self.resource)
        queryset = queryset.filter(business=business)
        if self.action == "list":
            validate_query(self.request, {self.exact_field, "page", "page_size"})
            if self.exact_field in self.request.query_params:
                value = exact_value(self.request, self.exact_field)
                queryset = queryset.filter(**{f"{self.exact_field}__exact": value})
        return queryset
