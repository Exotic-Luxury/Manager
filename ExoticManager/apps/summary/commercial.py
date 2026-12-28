from typing import cast
from uuid import UUID

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.businesses.access import module_access, request_business, require_module
from apps.common.document_selectors import outstanding_orders, unconverted_quotes
from apps.common.document_services import PURCHASE_ORDER, PURCHASE_QUOTE, SALES_ORDER, SALES_QUOTE
from apps.users.models import User


class CommercialWorkSerializer(serializers.Serializer):
    resource = serializers.CharField()
    workflow = serializers.CharField()
    count = serializers.IntegerField()


class CommercialWorkView(APIView):
    access_module = "summary"
    @extend_schema(responses=CommercialWorkSerializer(many=True))
    def get(self, request: Request, business_id: UUID) -> Response:
        user = cast(User, request.user)
        business = request_business(request, business_id)
        require_module(user, business, "summary")
        allowed = {module.code for module in module_access(user, business)}
        rows = []
        for spec in (SALES_QUOTE, SALES_ORDER, PURCHASE_QUOTE, PURCHASE_ORDER):
            if spec.resource in allowed:
                queryset = spec.model._default_manager.filter(business=business)
                pending = unconverted_quotes(queryset) if spec.quote else outstanding_orders(queryset, spec)
                rows.append({
                    "resource": spec.resource,
                    "workflow": "unconverted" if spec.quote else "open",
                    "count": pending.count(),
                })
        return Response(rows)
