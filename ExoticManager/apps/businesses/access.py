from dataclasses import dataclass
from typing import cast
from uuid import UUID

from django.db.models import QuerySet
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.request import Request

from apps.businesses.models import Business, BusinessMembership, Role
from apps.businesses.modules import MODULE_BY_CODE, MODULES
from apps.legacy_import.context import migration_business
from apps.users.models import ServiceCredential, User


@dataclass(frozen=True)
class ModuleAccess:
    code: str
    label: str
    group: str
    can_edit: bool
    can_administer: bool


def accessible_businesses(user: User) -> QuerySet[Business]:
    companies = Business.objects.filter(is_active=True, migration_status="active")
    if not user.is_authenticated or not user.is_active:
        return companies.none()
    if user.service_credential is not None:
        companies = companies.filter(pk=user.service_credential.business_id)
    if user.is_superuser:
        return companies
    return companies.filter(memberships__user=user)


def get_business(user: User, business_id: UUID) -> Business:
    try:
        return accessible_businesses(user).get(pk=business_id)
    except Business.DoesNotExist as exc:
        raise Http404 from exc


def request_business(request: Request, business_id: UUID) -> Business:
    """Reuse the authorized company within this DRF request only."""
    cached = getattr(request, "_authorized_tenant", None)
    actor = cast(User, request.user)
    if cached is not None and cached[0] is actor and cached[1].pk == business_id:
        return cached[1]
    business = get_business(actor, business_id)
    setattr(request, "_authorized_tenant", (actor, business))
    return business


def user_module_access(user: User, business: Business, *, code: str | None = None) -> list[ModuleAccess]:
    if not user.is_authenticated or not user.is_active or not business.is_active:
        return []
    if business.migration_status != "active" and not (
        user.is_superuser and migration_business.get() == business.pk
    ):
        return []
    modules = MODULES if code is None else (MODULE_BY_CODE[code],)
    enabled_modules = business.modules.filter(enabled=True)
    if code is not None:
        enabled_modules = enabled_modules.filter(code=code)
    if user.is_superuser:
        enabled = set(enabled_modules.values_list("code", flat=True))
        return [
            ModuleAccess(m.code, m.label, m.group, m.writable, True) for m in modules if m.code in enabled
        ]
    memberships = BusinessMembership.objects.filter(business=business, user=user)
    if code is not None:
        # The single-module check can establish membership and module enablement in one query.
        memberships = memberships.filter(business__modules__code=code, business__modules__enabled=True)
    membership = memberships.first()
    if membership is None:
        return []
    enabled = set(enabled_modules.values_list("code", flat=True)) if code is None else {code}
    grants = {}
    if not membership.all_modules:
        module_grants = membership.module_grants.all()
        if code is not None:
            module_grants = module_grants.filter(code=code)
        grants = dict(module_grants.values_list("code", "can_edit"))
    return [
        ModuleAccess(
            m.code,
            m.label,
            m.group,
            m.writable
            and membership.role != Role.VIEWER
            and (membership.all_modules or grants.get(m.code, False)),
            membership.role == Role.OWNER,
        )
        for m in modules
        if m.code in enabled
        and not m.superuser_only
        and (membership.all_modules or m.code in grants)
        and (not m.owner_only or membership.role == Role.OWNER)
    ]


def module_access(user: User, business: Business, *, code: str | None = None) -> list[ModuleAccess]:
    access = user_module_access(user, business, code=code)
    credential = getattr(user, "service_credential", None)
    if credential is None:
        return access
    if credential.business_id != business.pk:
        return []
    return [
        ModuleAccess(
            grant.code,
            grant.label,
            grant.group,
            grant.can_edit and credential.scopes[grant.code] is True,
            False,
        )
        for grant in access
        if grant.code in credential.scopes and not MODULE_BY_CODE[grant.code].owner_only and not MODULE_BY_CODE[grant.code].superuser_only
    ]


def require_module(user: User, business: Business, code: str, *, write: bool = False) -> None:
    if code not in MODULE_BY_CODE:
        raise Http404
    for grant in module_access(user, business, code=code):
        if grant.code == code:
            if write and not grant.can_edit:
                raise PermissionDenied("No tiene permiso para modificar este módulo.")
            return
    raise Http404


def lock_business(user: User, business: Business, module: str, *, write: bool = True) -> Business:
    locked = Business.objects.select_for_update().get(pk=business.pk)
    # A mutation waiting behind a business lock must use the current authority,
    # including a token revoked or rotated after authentication of the request.
    identity = User.objects.filter(pk=user.pk, is_active=True).values("is_superuser").first()
    if identity is None:
        raise AuthenticationFailed("El usuario ya no está autorizado.")
    user.is_superuser = identity["is_superuser"]
    credential = user.service_credential
    if credential is not None:
        current = ServiceCredential.objects.filter(
            pk=credential.pk,
            business=locked,
            user_id=user.pk,
            secret_digest=credential.secret_digest,
            revoked_at__isnull=True,
            expires_at__gt=timezone.now(),
        ).first()
        if current is None or (not user.is_superuser and not BusinessMembership.objects.filter(
            business=locked, user=user, role=Role.OWNER,
        ).exists()):
            raise AuthenticationFailed("La credencial de servicio ya no está autorizada.")
        user.service_credential = current
    require_module(user, locked, module, write=write)
    return locked


def require_owner(user: User, business: Business) -> None:
    if user.service_credential is not None or (
        not user.is_superuser
        and not BusinessMembership.objects.filter(user=user, business=business, role=Role.OWNER).exists()
    ):
        raise PermissionDenied("Esta operación requiere administración de empresa.")
