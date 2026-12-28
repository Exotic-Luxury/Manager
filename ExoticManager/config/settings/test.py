from .local import *  # noqa: F403
from .local import CHANNEL_LAYERS, DATABASES, DJANGO_VITE

DEBUG = False
DATABASES["default"]["TEST"] = {"NAME": "test_exoticmanager"}
CHANNEL_LAYERS["default"]["CONFIG"]["prefix"] = "exoticmanager_test"
DJANGO_VITE["default"]["dev_mode"] = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
WEBHOOK_ALLOWED_HOSTS = ["example.test", "127.0.0.1"]
WEBHOOK_ALLOW_HTTP = True
WEBHOOK_ALLOWED_PRIVATE_HOSTS = ["127.0.0.1"]
