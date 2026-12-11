from django.contrib import admin

from .models import GoodsReceipt, PurchaseOrder, PurchasePayment, PurchaseReturn

admin.site.register([PurchaseOrder, GoodsReceipt, PurchasePayment, PurchaseReturn])
