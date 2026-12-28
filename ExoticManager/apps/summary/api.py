from typing import cast
from uuid import UUID

from django.db.models import CharField, Count, Value
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.businesses.access import module_access, request_business, require_module
from apps.search.selectors import IDENTIFIERS
from apps.users.models import User


class MetricSerializer(serializers.Serializer):
    resource = serializers.CharField()
    label = serializers.CharField()  # type: ignore[assignment]
    count = serializers.IntegerField()


class SummaryView(APIView):
    access_module = "summary"
    @extend_schema(responses=MetricSerializer(many=True))
    def get(self, request: Request, business_id: UUID) -> Response:
        user = cast(User, request.user)
        business = request_business(request, business_id)
        require_module(user, business, "summary")
        grants = {grant.code: grant for grant in module_access(user, business)}
        visible = [spec for spec in IDENTIFIERS if spec.resource in grants]
        counts = {}
        if visible:
            queries = [
                spec.model._default_manager.filter(business=business)
                .order_by()
                .values("business_id")
                .annotate(resource=Value(spec.resource, output_field=CharField()), total=Count("pk"))
                .values("resource", "total")
                for spec in visible
            ]
            counts = {
                row["resource"]: row["total"]
                for row in queries[0].union(*queries[1:], all=True).order_by()
            }
        return Response([
            {"resource": spec.resource, "label": grants[spec.resource].label, "count": counts.get(spec.resource, 0)}
            for spec in visible
        ])
