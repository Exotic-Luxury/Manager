import hashlib
import re
import secrets
from datetime import timedelta
from uuid import UUID

from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from apps.businesses.models import BusinessMembership, Role
from apps.users.models import ServiceCredential, User

TOKEN_PATTERN = re.compile(r"exm_([0-9a-f-]{36})\.([A-Za-z0-9_-]{43})")


def new_token(credential: ServiceCredential) -> str:
    raw = secrets.token_urlsafe(32)
    credential.secret_digest = hashlib.sha256(raw.encode()).hexdigest()
    return f"exm_{credential.pk}.{raw}"


class ServiceTokenAuthentication(BaseAuthentication):
    def authenticate(self, request: Request) -> tuple[User, ServiceCredential] | None:
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != b"bearer":
            return None
        if len(header) != 2:
            raise AuthenticationFailed("Credencial de servicio inválida.")
        try:
            match = TOKEN_PATTERN.fullmatch(header[1].decode("ascii"))
            if not match:
                raise ValueError
            key = UUID(match.group(1))
        except (UnicodeError, ValueError) as exc:
            raise AuthenticationFailed("Credencial de servicio inválida.") from exc
        now = timezone.now()
        credential = (
            ServiceCredential.objects.select_related("user", "business")
            .filter(
                pk=key,
                revoked_at__isnull=True,
                expires_at__gt=now,
                user__is_active=True,
                business__is_active=True,
                business__migration_status="active",
            )
            .first()
        )
        digest = hashlib.sha256(match.group(2).encode()).hexdigest()
        if credential is None or not secrets.compare_digest(credential.secret_digest, digest):
            raise AuthenticationFailed("Credencial de servicio inválida o caducada.")
        user = credential.user
        if (
            not user.is_superuser
            and not BusinessMembership.objects.filter(
                business=credential.business, user=user, role=Role.OWNER
            ).exists()
        ):
            raise AuthenticationFailed("La credencial ya no tiene autorización.")
        user.service_credential = credential
        if credential.last_used_at is None or credential.last_used_at < now - timedelta(minutes=1):
            ServiceCredential.objects.filter(pk=credential.pk, revoked_at__isnull=True).update(
                last_used_at=now
            )
        return user, credential

    def authenticate_header(self, request: Request) -> str:
        return "Bearer"
