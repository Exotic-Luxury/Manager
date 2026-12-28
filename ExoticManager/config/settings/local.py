from .base import *  # noqa: F403
from .base import DATABASES, DJANGO_VITE, env

DEBUG = True
SECRET_KEY = env("DJANGO_SECRET_KEY", "local-exoticmanager-only-unsigned-development-configuration")
DATABASES["default"]["PASSWORD"] = env("POSTGRES_PASSWORD", "exoticmanager_local")
DJANGO_VITE["default"]["dev_mode"] = env("VITE_DEV", "1") == "1"
DJANGO_VITE["default"]["dev_server_host"] = env("VITE_HOST", "127.0.0.1")
DJANGO_VITE["default"]["dev_server_port"] = int(env("VITE_PORT", "5178"))
WEBHOOK_ALLOW_HTTP = env("WEBHOOK_ALLOW_HTTP") == "1"

if env("SMTP_HOST"):
    MAILERS = {"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend", "OPTIONS": {"host": env("SMTP_HOST"), "port": int(env("SMTP_PORT", "587")), "username": env("SMTP_USER"), "password": env("SMTP_PASSWORD"), "use_tls": env("SMTP_USE_TLS", "1") == "1", "timeout": 10}}}
