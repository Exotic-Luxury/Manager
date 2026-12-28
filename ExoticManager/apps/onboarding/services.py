from dataclasses import asdict, dataclass
from uuid import UUID

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.businesses.access import accessible_businesses
from apps.common.concurrency import require_version
from apps.onboarding.models import GUIDE_VERSION, GuideProgress, GuideStatus, GuideStep
from apps.users.models import User


@dataclass(frozen=True)
class GuideState:
    guide_version: int
    status: str
    step: str
    business_id: UUID | None
    version: int

    def as_dict(self) -> dict:
        return asdict(self)


def current_progress(user: User) -> GuideState:
    progress = GuideProgress.objects.filter(user=user, guide_version=GUIDE_VERSION).first()
    if progress is None:
        return GuideState(GUIDE_VERSION, GuideStatus.PENDING, GuideStep.WELCOME, None, 1)
    return state_for_user(progress, user)


def state_for_user(progress: GuideProgress, user: User) -> GuideState:
    business_id = progress.business_id
    if business_id is not None and not accessible_businesses(user).filter(pk=business_id).exists():
        business_id = None
    return GuideState(progress.guide_version, progress.status, progress.step, business_id, progress.version)


@transaction.atomic
def save_progress(*, user: User, version: int, status: str, step: str, business_id: UUID | None) -> GuideState:
    # A per-user row lock serializes creation and updates from separate sessions.
    user = User.objects.select_for_update().get(pk=user.pk)
    progress, _ = GuideProgress.objects.get_or_create(user=user, guide_version=GUIDE_VERSION)
    require_version(progress.version, version)
    if business_id is not None and not accessible_businesses(user).filter(pk=business_id).exists():
        raise ValidationError({"business_id": "La empresa no está disponible para su usuario."})
    if step != GuideStep.WELCOME and business_id is None:
        raise ValidationError({"business_id": "Seleccione una empresa para recorrer la guía."})
    if status == GuideStatus.COMPLETED and step != GuideStep.FINISH:
        raise ValidationError({"step": "La guía debe llegar a la finalización."})
    if (status, step, business_id) != (progress.status, progress.step, progress.business_id):
        progress.status = status
        progress.step = step
        progress.business_id = business_id
        progress.version += 1
        progress.save(update_fields=["status", "step", "business", "version", "updated_at"])
    return state_for_user(progress, user)
