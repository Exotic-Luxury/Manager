from django.conf import settings
from redis import Redis
from redis.exceptions import RedisError
from rest_framework.exceptions import APIException
from rest_framework.permissions import SAFE_METHODS
from rest_framework.throttling import BaseThrottle

from apps.users.rate_limit import RESERVE


class ServiceRateLimitUnavailable(APIException):
    status_code = 503
    default_detail = "La API de servicio no está disponible temporalmente."
    default_code = "service_unavailable"


class ServiceCredentialThrottle(BaseThrottle):
    def allow_request(self, request, view):
        credential = getattr(request.user, "service_credential", None)
        if credential is None:
            return True
        read = request.method in SAFE_METHODS
        limit = settings.SERVICE_API_READ_LIMIT if read else settings.SERVICE_API_WRITE_LIMIT
        kind = "read" if read else "write"
        prefix = settings.CHANNEL_LAYERS["default"]["CONFIG"]["prefix"]
        key = f"{prefix}:service_api:{credential.pk}:{kind}"
        try:
            with Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1) as redis:
                self.retry_after = int(
                    redis.eval(
                        RESERVE,
                        1,
                        key,
                        settings.SERVICE_API_WINDOW_SECONDS,
                        limit,
                    )
                )
        except RedisError as exc:
            raise ServiceRateLimitUnavailable from exc
        return self.retry_after == 0

    def wait(self):
        return self.retry_after
