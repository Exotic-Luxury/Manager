from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.employees.models import Employee, EmployeePayment
from apps.specialized.party_api import (
    PartySerializer,
    PartyViewSet,
    SettlementInput,
    SettlementOutput,
    SettlementViewSet,
    document_schema,
)


class EmployeeSerializer(PartySerializer):
    class Meta(PartySerializer.Meta):
        model = Employee
        fields = [*PartySerializer.Meta.fields, "address", "email"]


class EmployeeViewSet(PartyViewSet):
    queryset = Employee.objects.select_related("currency", "control_account")
    serializer_class = EmployeeSerializer
    resource = "employees"


class EmployeePaymentInput(SettlementInput):
    employee_id = TenantRelatedField(source="employee", queryset=Employee.objects.all())


class EmployeePaymentSerializer(SettlementOutput):
    employee_id = serializers.UUIDField()
    employee_name = serializers.CharField(source="employee.name")

    class Meta(SettlementOutput.Meta):
        model = EmployeePayment
        fields = [*SettlementOutput.Meta.fields, "employee_id", "employee_name"]
        read_only_fields = fields


@document_schema(EmployeePaymentInput, EmployeePaymentSerializer, ("reference", "employee_id"))
class EmployeePaymentViewSet(SettlementViewSet):
    queryset = EmployeePayment.objects.select_related("employee", "source")
    serializer_class = EmployeePaymentSerializer
    input_class = EmployeePaymentInput
    resource = "employees"
    kind = "employee_settlement"
    exact_fields = ("reference", "employee_id")
