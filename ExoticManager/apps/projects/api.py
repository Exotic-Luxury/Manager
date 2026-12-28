from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.filters import validate_query
from apps.common.json_contract import StrictModelSerializer
from apps.common.money import ExactDecimalField
from apps.projects.models import Project, ProjectBudget
from apps.projects.services import project_performance


class ProjectSerializer(StrictModelSerializer):
    code = serializers.CharField(max_length=32, allow_blank=True, trim_whitespace=False, required=False)

    class Meta:
        model = Project
        fields = ["id", "code", "name", "description", "is_active", "version"]
        read_only_fields = ["id", "version"]


class ProjectBudgetSerializer(StrictModelSerializer):
    project_id = TenantRelatedField(source="project", queryset=Project.objects.all())
    planned_income_base = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)
    planned_expenses_base = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)

    class Meta:
        model = ProjectBudget
        fields = ["id", "project_id", "start_date", "end_date", "planned_income_base", "planned_expenses_base", "description", "version"]
        read_only_fields = ["id", "version"]


class ProjectAccountPerformance(serializers.Serializer):
    account_id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    kind = serializers.CharField()
    amount_base = serializers.DecimalField(max_digits=None, decimal_places=8)


class ProjectPerformanceOutput(serializers.Serializer):
    start_date = serializers.DateField(allow_null=True)
    end_date = serializers.DateField()
    currency_code = serializers.CharField()
    income_base = serializers.DecimalField(max_digits=None, decimal_places=8)
    expenses_base = serializers.DecimalField(max_digits=None, decimal_places=8)
    net_income_base = serializers.DecimalField(max_digits=None, decimal_places=8)
    budget = ProjectBudgetSerializer(allow_null=True)
    income_variance_base = serializers.DecimalField(max_digits=None, decimal_places=8, allow_null=True)
    expense_variance_base = serializers.DecimalField(max_digits=None, decimal_places=8, allow_null=True)
    net_variance_base = serializers.DecimalField(max_digits=None, decimal_places=8, allow_null=True)
    accounts = ProjectAccountPerformance(many=True)


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class ProjectViewSet(CatalogViewSet):
    queryset = Project.objects.all()
    serializer_class = ProjectSerializer
    resource = "projects"
    exact_fields = ("code",)

    @extend_schema(responses=ProjectPerformanceOutput, parameters=[OpenApiParameter("date_from", str), OpenApiParameter("date_to", str)])
    @action(detail=True, methods=["get"])
    def performance(self, request, **kwargs):
        project = self.get_object()
        validate_query(request, {"date_from", "date_to"})
        start = serializers.DateField().run_validation(request.query_params["date_from"]) if "date_from" in request.query_params else None
        end = serializers.DateField().run_validation(request.query_params["date_to"]) if "date_to" in request.query_params else timezone.localdate()
        if start and start > end:
            raise serializers.ValidationError("La fecha inicial debe preceder a la final.")
        return Response(ProjectPerformanceOutput(project_performance(project,start,end)).data)


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("project_id", str)]))
class ProjectBudgetViewSet(CatalogViewSet):
    queryset = ProjectBudget.objects.all()
    serializer_class = ProjectBudgetSerializer
    resource = "projects"
    exact_fields = ("project_id",)

    def get_queryset(self):
        if not getattr(self,"swagger_fake_view",False) and self.action=="list" and "project_id" in self.request.query_params:
            serializers.UUIDField().run_validation(self.request.query_params["project_id"])
        return super().get_queryset()
