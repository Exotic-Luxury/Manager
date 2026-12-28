from django.contrib import admin

from apps.bank_and_cash_accounts.models import BankAccount
from apps.common.admin import ReadOnlyAdmin

admin.site.register(BankAccount, ReadOnlyAdmin)
