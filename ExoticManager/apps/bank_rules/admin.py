from django.contrib import admin

from apps.bank_rules.models import BankRule, BankRuleLine, BankStatementRow
from apps.common.admin import ReadOnlyAdmin

admin.site.register(BankRule, ReadOnlyAdmin)
admin.site.register(BankRuleLine, ReadOnlyAdmin)
admin.site.register(BankStatementRow, ReadOnlyAdmin)
