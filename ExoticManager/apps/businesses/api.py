from dataclasses import asdict
from typing import cast
from uuid import UUID

from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.businesses.access import accessible_businesses, get_business, module_access
from apps.businesses.models import Business
from apps.businesses.services import create_business
from apps.common.json_contract import StrictModelSerializer
from apps.users.models import User


class BusinessSerializer(StrictModelSerializer):
    currency_code = serializers.RegexField(r"^[A-Z]{3}$", default="COP")

    class Meta:
        model = Business
        fields = ["id", "name", "currency_code", "is_active"]
        read_only_fields = ["id", "is_active"]


class ModuleSerializer(serializers.Serializer):
    code = serializers.CharField()
    label = serializers.CharField()  # type: ignore[assignment]
    group = serializers.CharField()
    can_edit = serializers.BooleanField()
    can_administer = serializers.BooleanField()


class BusinessesView(APIView):
    @extend_schema(responses=BusinessSerializer(many=True))
    def get(self, request: Request) -> Response:
        return Response(BusinessSerializer(accessible_businesses(cast(User, request.user)), many=True).data)

    @extend_schema(request=BusinessSerializer, responses={201: BusinessSerializer})
    def post(self, request: Request) -> Response:
        user = cast(User, request.user)
        if not user.is_superuser or user.service_credential is not None:
            raise PermissionDenied("Se requiere administración del sistema.")
        serializer = BusinessSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        business = create_business(actor=user, **serializer.validated_data)
        return Response(BusinessSerializer(business).data, status=status.HTTP_201_CREATED)


class BusinessModulesView(APIView):
    @extend_schema(responses=ModuleSerializer(many=True))
    def get(self, request: Request, business_id: UUID) -> Response:
        user = cast(User, request.user)
        business = get_business(user, business_id)
        return Response([asdict(grant) for grant in module_access(user, business)])
