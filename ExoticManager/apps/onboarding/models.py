from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import UUIDModel

GUIDE_VERSION = 1


class GuideStatus(models.TextChoices):
    PENDING = "pending", "Pendiente"
    IN_PROGRESS = "in_progress", "En curso"
    PAUSED = "paused", "En pausa"
    COMPLETED = "completed", "Completada"
    SKIPPED = "skipped", "Omitida"


class GuideStep(models.TextChoices):
    WELCOME = "welcome", "Bienvenida"
    WORKSPACE = "workspace", "Empresa y navegación"
    SEARCH = "search", "Búsqueda"
    CATALOGS = "catalogs", "Catálogos"
    SALES = "sales", "Ventas"
    PURCHASES = "purchases", "Compras"
    INVENTORY = "inventory", "Inventario"
    TREASURY = "treasury", "Tesorería"
    REPORTS = "reports", "Contabilidad e informes"
    FINISH = "finish", "Finalización"


class GuideProgress(UUIDModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="guide_progress")
    guide_version = models.PositiveSmallIntegerField(default=GUIDE_VERSION)
    status = models.CharField(max_length=12, choices=GuideStatus.choices, default=GuideStatus.PENDING)
    step = models.CharField(max_length=16, choices=GuideStep.choices, default=GuideStep.WELCOME)
    business = models.ForeignKey("businesses.Business", null=True, blank=True, on_delete=models.SET_NULL)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "guide_version"], name="guide_user_version_unique"),
            models.CheckConstraint(condition=Q(guide_version__gte=1, version__gte=1), name="guide_positive_versions"),
            models.CheckConstraint(condition=Q(status__in=GuideStatus.values, step__in=GuideStep.values),
                                   name="guide_status_step_valid"),
            models.CheckConstraint(condition=~Q(status=GuideStatus.COMPLETED) | Q(step=GuideStep.FINISH),
                                   name="guide_completed_at_finish"),
        ]
