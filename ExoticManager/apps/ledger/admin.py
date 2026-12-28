from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.ledger.models import (
    Account,
    AccountGroup,
    AccountingPeriod,
    AccountingSource,
    DocumentSequence,
    Posting,
    PostingLine,
)

admin.site.register(Account, ReadOnlyAdmin)
admin.site.register(AccountGroup, ReadOnlyAdmin)
admin.site.register(AccountingPeriod, ReadOnlyAdmin)
admin.site.register(AccountingSource, ReadOnlyAdmin)
admin.site.register(DocumentSequence, ReadOnlyAdmin)
admin.site.register(Posting, ReadOnlyAdmin)
admin.site.register(PostingLine, ReadOnlyAdmin)
