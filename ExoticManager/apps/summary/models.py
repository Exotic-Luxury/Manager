from django.conf import settings
from django.db import models

from apps.common.models import BusinessRecord


class DashboardPreference(BusinessRecord):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    compact = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business", "user"], name="unique_dashboard_preference"),
        ]
