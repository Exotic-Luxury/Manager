from typing import cast

from django.contrib.admin import AdminSite
from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.exceptions import ValidationError
from django.http import HttpRequest
from rest_framework.exceptions import APIException

from apps.users.rate_limit import clear_login_failures, reserve_login


class PlatformAdminAuthenticationForm(AdminAuthenticationForm):
    def clean(self):
        request = cast(HttpRequest, self.request)
        username = self.cleaned_data.get("username")
        if username and self.cleaned_data.get("password"):
            try:
                reserve_login(request, username)
            except APIException as exc:
                raise ValidationError(str(exc.detail)) from exc
        cleaned = super().clean()
        if self.get_user() is not None and username:
            clear_login_failures(request, username)
        return cleaned

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_superuser:
            raise ValidationError("Se requiere un administrador de plataforma.")


class PlatformAdminSite(AdminSite):
    login_form = PlatformAdminAuthenticationForm

    def has_permission(self, request):
        return super().has_permission(request) and request.user.is_superuser
