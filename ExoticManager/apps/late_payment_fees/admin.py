from django.apps import apps
from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin

for model in apps.get_app_config("late_payment_fees").get_models():
    admin.site.register(model, ReadOnlyAdmin)
