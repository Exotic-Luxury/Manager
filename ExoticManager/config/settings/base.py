import os
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[2]


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_list(name: str, default: str = "") -> list[str]:
    return [value.strip() for value in env(name, default).split(",") if value.strip()]


SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
WEBSOCKET_ALLOWED_ORIGINS = env_list(
    "DJANGO_WEBSOCKET_ALLOWED_ORIGINS",
    "http://localhost,http://127.0.0.1,http://localhost:8010,http://127.0.0.1:8010",
)
AUTH_LOGIN_WINDOW_SECONDS = int(env("AUTH_LOGIN_WINDOW_SECONDS", "300"))
AUTH_LOGIN_ACCOUNT_LIMIT = int(env("AUTH_LOGIN_ACCOUNT_LIMIT", "10"))
AUTH_LOGIN_IP_LIMIT = int(env("AUTH_LOGIN_IP_LIMIT", "120"))
AUTH_LOGIN_GLOBAL_ACCOUNT_LIMIT = int(env("AUTH_LOGIN_GLOBAL_ACCOUNT_LIMIT", "30"))
AUTH_TRUST_PROXY_IP = False
SERVICE_API_WINDOW_SECONDS = int(env("SERVICE_API_WINDOW_SECONDS", "60"))
SERVICE_API_READ_LIMIT = int(env("SERVICE_API_READ_LIMIT", "600"))
SERVICE_API_WRITE_LIMIT = int(env("SERVICE_API_WRITE_LIMIT", "120"))
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

INSTALLED_APPS = [
    "daphne",
    "apps.common.apps.PlatformAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "django_vite",
    "apps.common.apps.CommonConfig",
    "apps.users",
    "apps.onboarding",
    "apps.businesses",
    "apps.customers",
    "apps.suppliers",
    "apps.inventory_items",
    "apps.inventory_kits",
    "apps.production_orders",
    "apps.inventory_locations",
    "apps.goods_receipts",
    "apps.delivery_notes",
    "apps.inventory_transfers",
    "apps.inventory_write_offs",
    "apps.non_inventory_items",
    "apps.sales_quotes",
    "apps.purchase_quotes",
    "apps.sales_orders",
    "apps.purchase_orders",
    "apps.sales_invoices",
    "apps.credit_notes",
    "apps.debit_notes",
    "apps.purchase_invoices",
    "apps.payments",
    "apps.receipts",
    "apps.audit",
    "apps.integrations",
    "apps.summary",
    "apps.search",
    "apps.ledger",
    "apps.currencies",
    "apps.taxes",
    "apps.divisions",
    "apps.projects",
    "apps.backups",
    "apps.document_templates",
    "apps.bank_rules",
    "apps.specialized",
    "apps.fixed_assets",
    "apps.intangible_assets",
    "apps.depreciation_entries",
    "apps.amortization_entries",
    "apps.employees",
    "apps.payslips",
    "apps.expense_claims",
    "apps.investments",
    "apps.capital_accounts",
    "apps.special_accounts",
    "apps.late_payment_fees",
    "apps.billable_time",
    "apps.folders",
    "apps.support",
    "apps.extensions",
    "apps.customer_portals",
    "apps.recurring_transactions",
    "apps.withholding_tax_receipts",
    "apps.bank_and_cash_accounts",
    "apps.inter_account_transfers",
    "apps.bank_reconciliations",
    "apps.custom_fields",
    "apps.journal_entries",
    "apps.opening_balances",
    "apps.business_settings",
    "apps.reports",
    "apps.observability",
    "apps.legacy_import",
    "apps.attachments",
    "apps.emails",
]

MIDDLEWARE = [
    "apps.observability.middleware.RequestTelemetryMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "apps.common.middleware.PrivateResponseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

DATABASES: dict[str, dict[str, Any]] = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "exoticmanager"),
        "USER": env("POSTGRES_USER", "exoticmanager"),
        "PASSWORD": env("POSTGRES_PASSWORD"),
        "HOST": env("POSTGRES_HOST", "127.0.0.1"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "ATOMIC_REQUESTS": False,
        "CONN_MAX_AGE": 0,
    }
}
REDIS_URL = env("REDIS_URL", "redis://127.0.0.1:56379/0")
CHANNEL_LAYERS: dict[str, dict[str, Any]] = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [{"address": REDIS_URL, "socket_timeout": 15, "socket_connect_timeout": 5}],
            "prefix": env("CHANNEL_PREFIX", "exoticmanager"),
        },
    }
}

AUTH_USER_MODEL = "users.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "es"
TIME_ZONE = "America/Bogota"
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_FAILURE_VIEW = "apps.common.views.csrf_failure"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
VITE_BUILD = BASE_DIR / "static_build"
STATICFILES_DIRS = [("vite", VITE_BUILD)] if VITE_BUILD.is_dir() else []
DJANGO_VITE = {
    "default": {
        "dev_mode": False,
        "manifest_path": VITE_BUILD / "manifest.json",
        "static_url_prefix": "vite",
    }
}
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.users.authentication.ServiceTokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
        "apps.businesses.permissions.BusinessAccessPermission",
    ],
    "DEFAULT_THROTTLE_CLASSES": ["apps.users.throttling.ServiceCredentialThrottle"],
    "DEFAULT_PARSER_CLASSES": ["apps.common.json_contract.StrictJSONParser"],
    "DEFAULT_RENDERER_CLASSES": ["apps.common.json_contract.StrictJSONRenderer"],
    "DEFAULT_METADATA_CLASS": "apps.common.metadata.SnakeCaseMetadata",
    "EXCEPTION_HANDLER": "apps.common.json_contract.api_exception_handler",
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.ApiPagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "PAGE_SIZE": 25,
    "COERCE_DECIMAL_TO_STRING": True,
}
SPECTACULAR_SETTINGS = {
    "ENUM_NAME_OVERRIDES": {
        "RecurringFrequencyEnum": "apps.recurring_transactions.models.Frequency.choices",
        "ProductionLineKindEnum": "apps.production_orders.models.LineKind.choices",
        "SupportPriorityEnum": "apps.support.models.SupportPriority.choices",
        "SupportStatusEnum": "apps.support.models.SupportStatus.choices",
        "BillableTimeSettlementModeEnum": "apps.billable_time.models.SettlementMode.choices",
        "BankRuleAllocationModeEnum": "apps.bank_rules.models.AllocationMode.choices",
        "TaxModeEnum": "apps.taxes.models.TaxMode.choices",
        "DocumentResourceEnum": "apps.document_templates.models.DocumentResource.choices",
        "RecoveryJobStatusEnum": "apps.backups.models.JobStatus.choices",
        "DocumentStatusEnum": "apps.common.document_models.DocumentStatus.choices",
        "WebhookDeliveryStatusEnum": "apps.integrations.models.DeliveryStatus.choices",
    },
    "TITLE": "ExoticManager API",
    "DESCRIPTION": "API interna de gestión multiempresa.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}
MAILERS: dict[str, dict[str, Any]] = {
    "default": {"BACKEND": "django.core.mail.backends.console.EmailBackend"}
}
WEBHOOK_ALLOWED_HOSTS = env_list("WEBHOOK_ALLOWED_HOSTS")
WEBHOOK_ALLOW_HTTP = False
WEBHOOK_ALLOWED_PRIVATE_HOSTS = env_list("WEBHOOK_ALLOWED_PRIVATE_HOSTS")
WEBHOOK_ALLOWED_PORTS = [int(value) for value in env_list("WEBHOOK_ALLOWED_PORTS", "443")]
WEBHOOK_ENCRYPTION_KEYS = env_list("WEBHOOK_ENCRYPTION_KEYS")
WEBHOOK_CA_BUNDLE = env("WEBHOOK_CA_BUNDLE")
OBSERVABILITY_METRICS_TOKEN = env("OBSERVABILITY_METRICS_TOKEN")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "apps.observability.logging.JsonFormatter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
        "daphne": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "apps": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}

BACKUP_ROOT = Path(env("BACKUP_ROOT", str(BASE_DIR / "var/backups")))
BACKUP_COMMAND_TIMEOUT = int(env("BACKUP_COMMAND_TIMEOUT", "3600"))

OPERATIONAL_EMAIL_FROM = env("OPERATIONAL_EMAIL_FROM", "no-reply@exoticmanager.local")
