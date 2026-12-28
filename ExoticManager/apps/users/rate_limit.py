import hashlib
import ipaddress

from django.conf import settings
from django.http import HttpRequest
from redis import Redis
from redis.exceptions import RedisError
from rest_framework.exceptions import APIException, Throttled


class LoginUnavailable(APIException):
    status_code = 503
    default_detail = "El inicio de sesión no está disponible temporalmente."
    default_code = "login_unavailable"


# Check all counters and reserve an attempt in one operation across processes.
RESERVE = """
local wait = 0
for i, key in ipairs(KEYS) do
    if tonumber(redis.call('GET', key) or '0') >= tonumber(ARGV[i + 1]) then
        wait = math.max(wait, redis.call('TTL', key), 1)
    end
end
if wait > 0 then return wait end
for _, key in ipairs(KEYS) do
    if redis.call('INCR', key) == 1 then
        redis.call('EXPIRE', key, ARGV[1])
    end
end
return 0
"""


def source_ip(request: HttpRequest) -> str:
    try:
        address = ipaddress.ip_address(request.META.get("REMOTE_ADDR", ""))
        # The production reverse proxy overwrites X-Forwarded-For. Direct
        # callers must have no way to select an arbitrary throttling identity.
        if settings.AUTH_TRUST_PROXY_IP and (address.is_private or address.is_loopback):
            forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
            if forwarded and "," not in forwarded:
                try:
                    address = ipaddress.ip_address(forwarded)
                except ValueError:
                    pass
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return str(address)
    except ValueError:
        return "unknown"


def login_keys(request: HttpRequest, identity: str) -> tuple[str, str, str]:
    prefix = settings.CHANNEL_LAYERS["default"]["CONFIG"]["prefix"] + ":login:"
    account = hashlib.sha256(identity.strip().casefold().encode()).hexdigest()
    source = source_ip(request)
    return prefix + "pair:" + account + ":" + source, prefix + "account:" + account, prefix + "ip:" + source


def reserve_login(request: HttpRequest, identity: str) -> None:
    try:
        with Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1) as redis:
            wait = redis.eval(
                RESERVE,
                3,
                *login_keys(request, identity),
                settings.AUTH_LOGIN_WINDOW_SECONDS,
                settings.AUTH_LOGIN_ACCOUNT_LIMIT,
                settings.AUTH_LOGIN_GLOBAL_ACCOUNT_LIMIT,
                settings.AUTH_LOGIN_IP_LIMIT,
            )
    except RedisError as exc:
        raise LoginUnavailable from exc
    if wait:
        raise Throttled(wait=int(wait))


def clear_login_failures(request: HttpRequest, identity: str) -> None:
    # Keep the source-wide cap even after a successful credential check.
    try:
        with Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1) as redis:
            redis.delete(*login_keys(request, identity)[:2])
    except RedisError:
        pass
