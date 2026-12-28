from typing import cast

from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.concurrency import expected_version
from apps.common.json_contract import StrictSerializer
from apps.onboarding.models import GuideStatus, GuideStep
from apps.onboarding.services import GuideState, current_progress, save_progress
from apps.users.models import User


class GuideProgressOutput(serializers.Serializer):
    guide_version = serializers.IntegerField()
    status = serializers.ChoiceField(choices=GuideStatus.choices)
    step = serializers.ChoiceField(choices=GuideStep.choices)
    business_id = serializers.UUIDField(allow_null=True)
    version = serializers.IntegerField()


class GuideProgressInput(StrictSerializer):
    status = serializers.ChoiceField(choices=[
        (value, label) for value, label in GuideStatus.choices if value != GuideStatus.PENDING
    ])
    step = serializers.ChoiceField(choices=GuideStep.choices)
    business_id = serializers.UUIDField(allow_null=True)


class GuideProgressView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def output(self, state: GuideState) -> Response:
        return Response(GuideProgressOutput(state.as_dict()).data,
                        headers={"ETag": f'"{state.version}"'})

    @extend_schema(responses=GuideProgressOutput)
    def get(self, request: Request) -> Response:
        return self.output(current_progress(cast(User, request.user)))

    @extend_schema(request=GuideProgressInput, responses=GuideProgressOutput,
                   parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)])
    def put(self, request: Request) -> Response:
        version = expected_version(request)
        serializer = GuideProgressInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.output(save_progress(user=cast(User, request.user), version=version,
                                         **serializer.validated_data))
