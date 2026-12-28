from django.apps import apps
from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin

for model in apps.get_app_config("special_accounts").get_models():
    admin.site.register(model, ReadOnlyAdmin)
