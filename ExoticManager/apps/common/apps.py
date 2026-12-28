from django.apps import AppConfig
from django.contrib.admin.apps import AdminConfig


class CommonConfig(AppConfig):
    name = "apps.common"


class PlatformAdminConfig(AdminConfig):
    default_site = "apps.common.admin_site.PlatformAdminSite"
