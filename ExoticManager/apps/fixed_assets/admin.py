from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.fixed_assets.models import AssetAcquisition, AssetComponent, AssetDisposal, FixedAsset

admin.site.register(FixedAsset, ReadOnlyAdmin)
admin.site.register(AssetAcquisition, ReadOnlyAdmin)
admin.site.register(AssetDisposal, ReadOnlyAdmin)
admin.site.register(AssetComponent, ReadOnlyAdmin)
