from typing import cast
from uuid import UUID

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.generics import GenericAPIView
from rest_framework.request import Request
from rest_framework.response import Response

from apps.businesses.access import request_business
from apps.common.filters import exact_value, validate_query
from apps.common.pagination import ApiPagination
from apps.search.selectors import exact_matches
from apps.users.models import User

SEARCH_FIELDS = {"q", "code", "item_code", "reference"}


class SearchResultSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    resource = serializers.CharField()
    matched_field = serializers.CharField()
    matched_value = serializers.CharField()
    label = serializers.CharField(allow_blank=True)  # type: ignore[assignment]


class DirectSearchView(GenericAPIView):
    serializer_class = SearchResultSerializer
    pagination_class = ApiPagination

    @extend_schema(
        parameters=[
            OpenApiParameter(
                field, str, description="Igualdad exacta. Enviar uno de q, code, item_code o reference."
            )
            for field in sorted(SEARCH_FIELDS)
        ],
        responses=SearchResultSerializer(many=True),
    )
    def get(self, request: Request, business_id: UUID) -> Response:
        user = cast(User, request.user)
        business = request_business(request, business_id)
        validate_query(request, SEARCH_FIELDS | {"page", "page_size"})
        supplied = SEARCH_FIELDS & set(request.query_params)
        if len(supplied) != 1:
            raise ValidationError("Envíe exactamente uno de q, code, item_code o reference.")
        key = supplied.pop()
        value = exact_value(request, key)
        results = exact_matches(user, business, value, None if key == "q" else key)
        page = self.paginate_queryset(results)
        return self.get_paginated_response(self.get_serializer(page, many=True).data)
