
from django import forms

from apps.catalog.models import Product
from apps.core.forms import BootstrapFormMixin
from .scope import PromotionScope
from django.db.models import Q
from .models import Promotion


class PromotionForm(BootstrapFormMixin, forms.ModelForm):

    class Meta:
        model = Promotion
        fields = [
            "name",
            "description",
            "products",
            "stores",
            "discount_type",
            "discount_value",
            "starts_on",
            "ends_on",
            "is_active",
        ]

        widgets = {
            "description": forms.Textarea(attrs={"rows": 2}),
            "products": forms.SelectMultiple(attrs={"size": 8}),
            "stores": forms.SelectMultiple(attrs={"size": 5}),
            "discount_value": forms.NumberInput(attrs={
                "step": "0.01",
                "min": "0.01",
            }),
            "starts_on": forms.DateInput(attrs={"type": "date"}),
            "ends_on": forms.DateInput(attrs={"type": "date"}),
        }

        help_texts = {
            "products": "Select the products included in this promotion.",
            "stores": "Leave empty to cover all stores in this business.",
            "discount_value": "Enter a percentage or fixed currency amount.",
        }

    def __init__(self, *args, user=None, workspace_request=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.scope = PromotionScope(user, workspace_request)
        if not self.instance.pk:
            self.instance.business_entity_id = self.scope.business_id
        self.fields["products"].queryset = Product.objects.filter(
            is_active=True, business_entity_id=self.scope.business_id,
        ).order_by("name")
        self.fields["stores"].queryset = self.scope.stores
        if getattr(workspace_request, "promotion_scope", None):
            from apps.catalog.business_scope import business_products
            self.fields["products"].queryset = business_products(self.scope.business_id).filter(is_active=True).order_by("name")
            self.fields.pop("is_active")
            if not self.instance.pk:
                self.instance.is_active = False
            if self.scope.branch_id:
                self.initial["stores"] = [self.scope.branch_id]
                self.fields["stores"].required = True
                self.fields["stores"].help_text = "This promotion applies to the selected branch only."

    
    def preview_prices(self):
        from apps.catalog.models import ProductVariant
        from apps.catalog.business_scope import business_variants
        variants = business_variants(ProductVariant.objects.all(), self.scope.business_id).filter(
            product__in=self.fields["products"].queryset, is_active=True,
        ).order_by("product_id", "sku")
        prices = {}
        for pk, sku, price in variants.values_list("product_id", "sku", "selling_price"):
            prices.setdefault(str(pk), []).append([sku, str(price)])
        return prices

    def clean(self):
        cleaned_data = super().clean()

        discount_type = cleaned_data.get("discount_type")
        discount_value = cleaned_data.get("discount_value")
        products = cleaned_data.get("products")
        stores = cleaned_data.get("stores")
        starts_on = cleaned_data.get("starts_on")
        ends_on = cleaned_data.get("ends_on")
        is_active = cleaned_data.get("is_active")

        if (
            discount_type == Promotion.DiscountType.PERCENT
            and discount_value is not None
            and discount_value > 100
        ):
            self.add_error(
                "discount_value",
                "Percentage discount cannot exceed 100%."
            )

        if products is not None and not products.exists():
            self.add_error(
                "products",
                "Select at least one product for this promotion."
            )

        user_store_id = self.scope.branch_id

        if user_store_id and stores is not None and not stores.exists():
            self.add_error(
                "stores",
                "A store-specific user cannot create a global promotion."
            )

        # Check for conflicting promotions.
        if (
            is_active
            and products is not None
            and products.exists()
            and starts_on
            and ends_on
            and stores is not None
        ):
            conflicts = self.scope.visible().filter(
                is_active=True,
                products__in=products,
                starts_on__lte=ends_on,
                ends_on__gte=starts_on,
            )

            # Exclude the current promotion when editing.
            if self.instance.pk:
                conflicts = conflicts.exclude(pk=self.instance.pk)

            # If specific stores are selected, check for:
            # 1. Existing global promotions.
            # 2. Existing promotions assigned to the same stores.
            #
            # If no stores are selected, the new promotion is global,
            # so check all existing store assignments.
            if stores.exists():
                conflicts = conflicts.filter(
                    Q(stores__isnull=True) | Q(stores__in=stores)
                )

            conflict = conflicts.distinct().first()

            if conflict:
                self.add_error(
                    "products",
                    (
                        f"Promotion conflict: '{conflict.name}' already "
                        "covers one or more selected products during "
                        "overlapping dates and store coverage. "
                        "Please adjust the dates, products, or stores."
                    )
                )

            # Informational warnings for products already covered
            # by other active promotions.
            self.covered_product_warnings = self.scope.visible().filter(
                is_active=True,
                products__in=products,
            ).exclude(
                pk=self.instance.pk if self.instance.pk else None
            ).distinct().order_by("starts_on") if products is not None else []
            
        return cleaned_data
