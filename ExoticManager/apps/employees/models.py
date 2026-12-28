from django.db import models

from apps.specialized.party_models import Party, Settlement


class Employee(Party):
    address = models.TextField(blank=True)
    email = models.EmailField(blank=True)


class EmployeePayment(Settlement):
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name="payments")
