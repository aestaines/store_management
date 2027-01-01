from django.urls import path
from .credit_views import policy_detail

app_name = "customer_credit"
urlpatterns = [path("<int:pk>/", policy_detail, name="policy")]
