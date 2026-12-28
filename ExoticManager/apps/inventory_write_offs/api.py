from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.common.stock_api import StockInput, StockLineOutput, StockOutput, StockViewSet
from apps.common.stock_services import WRITE_OFF
from apps.inventory_write_offs.models import InventoryWriteOff
from apps.ledger.models import Account, AccountKind, AccountRole
from apps.projects.models import Project


class WriteOffInput(StockInput):
    project_id = TenantRelatedField(source="project",queryset=Project.objects.all(),allow_null=True,required=False)
    expense_account_id = TenantRelatedField(source="expense_account", queryset=Account.objects.filter(group__kind=AccountKind.EXPENSE, role=AccountRole.GENERAL), required=True)


class WriteOffLineOutput(StockLineOutput):
    cost_base = serializers.SerializerMethodField()

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_cost_base(self, obj) -> str | None:
        layer = next((row for row in obj.stockcostlayer_set.all() if row.reversal_of_id is None), None)
        return format(-layer.value_base, "f") if layer else None


class WriteOffOutput(StockOutput):
    project_id = serializers.UUIDField(allow_null=True)
    expense_account_id = serializers.UUIDField()
    expense_account_name = serializers.CharField(source="expense_account.name")
    total_base = serializers.DecimalField(max_digits=24, decimal_places=8)
    lines = WriteOffLineOutput(many=True)
    posting_id = serializers.SerializerMethodField()

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_posting_id(self, obj) -> str | None:
        if not obj.source_id:
            return None
        return str(next(post for post in obj.source.postings.all() if post.reversal_of_id is None).pk)


@extend_schema_view(
    create=extend_schema(request=WriteOffInput, responses={201: WriteOffOutput}),
    update=extend_schema(request=WriteOffInput, responses=WriteOffOutput,
                         parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)]),
)
class InventoryWriteOffViewSet(StockViewSet):
    resource = "inventory_write_offs"
    spec = WRITE_OFF
    queryset = InventoryWriteOff.objects.select_related("location", "expense_account", "source").prefetch_related(
        "lines__stockcostlayer_set", "source__postings"
    )
    input_class = WriteOffInput
    serializer_class = WriteOffOutput
