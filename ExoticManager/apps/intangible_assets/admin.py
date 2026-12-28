from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.intangible_assets.models import IntangibleAcquisition, IntangibleAsset, IntangibleDisposal

admin.site.register(IntangibleAsset, ReadOnlyAdmin)
admin.site.register(IntangibleAcquisition, ReadOnlyAdmin)
admin.site.register(IntangibleDisposal, ReadOnlyAdmin)
