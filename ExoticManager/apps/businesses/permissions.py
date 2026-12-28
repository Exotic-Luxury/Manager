from typing import cast

from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.businesses.access import request_business, require_module
from apps.users.models import User


class BusinessAccessPermission(BasePermission):
    """Authorize the tenant before dispatch, including DRF metadata and unsupported methods."""

    def has_permission(self, request, view) -> bool:
        business_id = view.kwargs.get("business_id")
        if business_id is None:
            return True
        actor = cast(User, request.user)
        authorize = getattr(view, "business", None)
        if callable(authorize):
            action = getattr(view, "action", None)
            write = (
                request.method not in SAFE_METHODS
                and action is not None
                and action not in getattr(view, "read_actions", ())
            )
            authorize(write=write)
        else:
            business = request_business(request, business_id)
            module = getattr(view, "access_module", None)
            if callable(module):
                module = module(view.kwargs)
            if module:
                require_module(actor, business, module)
        return True


class SystemAdministratorPermission(BasePermission):
    def has_permission(self, request, view) -> bool:
        user = cast(User, request.user)
        return bool(
            user.is_authenticated and user.is_active and user.is_superuser and user.service_credential is None
        )
