from django.contrib import admin

from apps.common.admin import ReadOnlyAdmin
from apps.goods_receipts.models import GoodsReceipt, GoodsReceiptInvoiceLink

admin.site.register(GoodsReceipt, ReadOnlyAdmin)

admin.site.register(GoodsReceiptInvoiceLink, ReadOnlyAdmin)
