from django.apps import apps
from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin

for model in apps.get_app_config("investments").get_models():
    admin.site.register(model, ReadOnlyAdmin)
