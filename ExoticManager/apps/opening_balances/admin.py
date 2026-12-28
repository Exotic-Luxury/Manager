from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.opening_balances.models import (
    OpeningBalanceImport,
    OpeningBalanceLine,
    OpeningInventoryCommitment,
    OpeningInventoryItem,
    OpeningInventoryLocation,
)

admin.site.register(OpeningBalanceImport, ReadOnlyAdmin)
admin.site.register(OpeningBalanceLine, ReadOnlyAdmin)

admin.site.register(OpeningInventoryItem, ReadOnlyAdmin)
admin.site.register(OpeningInventoryLocation, ReadOnlyAdmin)
admin.site.register(OpeningInventoryCommitment, ReadOnlyAdmin)
