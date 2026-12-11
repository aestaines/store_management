from decimal import Decimal

from django import forms

from apps.catalog.models import Category, ProductVariant
from apps.catalog.widgets import VariantPickerWidget
from apps.core.forms import BootstrapFormMixin
from apps.stores.models import Warehouse, Store

from apps.core.scope import scoped_store_id

from .models import StockMovement
from .selectors import allowed_warehouses



class WarehouseSelect(forms.Select):
    """
    Adds the warehouse's store ID to each HTML option,
    allowing JavaScript to filter warehouses by store.
    """

    def create_option(self, name, value, label, selected, index,
                      subindex=None, attrs=None):

        option = super().create_option(
            name, value, label, selected, index,
            subindex=subindex, attrs=attrs
        )

        instance = getattr(value, "instance", None)

        if instance:
            option["attrs"]["data-store-id"] = str(instance.store_id)

        return option

class AdjustForm(BootstrapFormMixin, forms.Form):
    ACTIONS = [
        ("add", "Add stock (found items / correction)"),
        ("remove", "Remove stock (correction)"),
        ("damaged", "Damaged goods"),
        ("expired", "Expired goods"),
    ]

    store = forms.ModelChoiceField(
        queryset=Store.objects.none(),
        label="Store"
    )

    warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.none(),
        label="Warehouse",
        widget=WarehouseSelect()
    )

    variant = forms.ModelChoiceField(
        queryset=ProductVariant.objects.select_related(
            "product", "product__base_unit"
        ),
        widget=VariantPickerWidget(),
        label="Product"
    )

    action = forms.ChoiceField(choices=ACTIONS)

    quantity = forms.DecimalField(
        max_digits=14,
        decimal_places=3,
        min_value=Decimal("0.001"),
        help_text="In the product's base unit (shown in the stock overview)."
    )

    batch_number = forms.CharField(
        max_length=60,
        required=False,
        label="Batch / lot number",
        help_text="Only needed when adding stock of a batch-tracked product."
    )

    expiry_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"type": "date"})
    )

    note = forms.CharField(
        max_length=255,
        label="Reason",
        help_text="Why is this change being made?"
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)

        stores = Store.objects.filter(is_active=True)
        warehouses = allowed_warehouses(user)

        user_store_id = scoped_store_id(user)

        if user_store_id:
            stores = stores.filter(pk=user_store_id)

        self.fields["store"].queryset = stores

        data = self.data if self.is_bound else self.initial
        store_id = data.get("store")

        if self.is_bound:
            self.fields["warehouse"].queryset = (
                warehouses.filter(store_id=store_id)
                if store_id else warehouses.none()
            )
        else:
            self.fields["warehouse"].queryset = warehouses

    def clean(self):
        data = super().clean()

        store = data.get("store")
        warehouse = data.get("warehouse")
        variant = data.get("variant")
        qty = data.get("quantity")

        if store and warehouse:
            if warehouse.store_id != store.pk:
                self.add_error(
                    "warehouse",
                    "The selected warehouse does not belong to the selected store."
                )

        if variant and qty is not None:
            if not variant.product.base_unit.allow_decimal and qty != qty.to_integral_value():
                self.add_error(
                    "quantity",
                    f"{variant.product.base_unit.name} cannot be split; enter a whole number."
                )

            if (
                data.get("action") == "add"
                and variant.product.track_expiry
                and not data.get("expiry_date")
            ):
                self.add_error(
                    "expiry_date",
                    "This product tracks expiry, so an expiry date is required."
                )

        return data

    def movement_type_and_sign(self):
        action = self.cleaned_data["action"]
        qty = self.cleaned_data["quantity"]

        if action == "add":
            return StockMovement.Type.ADJUSTMENT, qty

        if action == "remove":
            return StockMovement.Type.ADJUSTMENT, -qty

        return (
            StockMovement.Type.DAMAGED
            if action == "damaged"
            else StockMovement.Type.EXPIRED,
            qty
        )



# class TransferForm(BootstrapFormMixin, forms.Form):
    
#     from_warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.none(), label="From")
#     to_warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.none(), label="To")
#     note = forms.CharField(max_length=255, required=False)

#     def __init__(self, *args, user, **kwargs):
#         super().__init__(*args, **kwargs)
#         qs = allowed_warehouses(user)
#         self.fields["from_warehouse"].queryset = qs
#         self.fields["to_warehouse"].queryset = qs

#     def clean(self):
#         data = super().clean()
#         if data.get("from_warehouse") and data.get("from_warehouse") == data.get("to_warehouse"):
#             self.add_error("to_warehouse", "Choose a different location from the source.")
#         return data



class TransferForm(BootstrapFormMixin, forms.Form):

    from_store = forms.ModelChoiceField(
        queryset=Store.objects.none(),
        label="From Store"
    )

    from_warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.none(),
        label="From Warehouse",
        widget=WarehouseSelect()
    )

    to_store = forms.ModelChoiceField(
        queryset=Store.objects.none(),
        label="To Store"
    )

    to_warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.none(),
        label="To Warehouse",
        widget=WarehouseSelect()
    )

    note = forms.CharField(
        max_length=255,
        required=False
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)

        # Authorized stores and warehouses
        stores = Store.objects.filter(is_active=True)
        warehouses = allowed_warehouses(user)

        # Restrict users assigned to a particular store
        user_store_id = scoped_store_id(user)

        if user_store_id:
            stores = stores.filter(pk=user_store_id)

        self.fields["from_store"].queryset = stores
        self.fields["to_store"].queryset = stores

        # Get selected stores
        data = self.data if self.is_bound else self.initial

        from_store_id = data.get("from_store")
        to_store_id = data.get("to_store")

        # Warehouse dropdowns
        if self.is_bound:
            self.fields["from_warehouse"].queryset = (
                warehouses.filter(store_id=from_store_id)
                if from_store_id else warehouses.none()
            )

            self.fields["to_warehouse"].queryset = (
                warehouses.filter(store_id=to_store_id)
                if to_store_id else warehouses.none()
            )
        else:
            self.fields["from_warehouse"].queryset = warehouses
            self.fields["to_warehouse"].queryset = warehouses

    def clean(self):
        cleaned_data = super().clean()

        from_store = cleaned_data.get("from_store")
        to_store = cleaned_data.get("to_store")

        from_warehouse = cleaned_data.get("from_warehouse")
        to_warehouse = cleaned_data.get("to_warehouse")

        if from_store and from_warehouse:
            if from_warehouse.store_id != from_store.pk:
                self.add_error(
                    "from_warehouse",
                    "Source warehouse does not belong to the selected store."
                )

        if to_store and to_warehouse:
            if to_warehouse.store_id != to_store.pk:
                self.add_error(
                    "to_warehouse",
                    "Destination warehouse does not belong to the selected store."
                )

        if from_warehouse and to_warehouse:
            if from_warehouse.pk == to_warehouse.pk:
                self.add_error(
                    "to_warehouse",
                    "Source and destination warehouses must be different."
                )

        return cleaned_data


# class CountForm(BootstrapFormMixin, forms.Form):
#     warehouse = forms.ModelChoiceField(queryset=Warehouse.objects.none())
#     category = forms.ModelChoiceField(queryset=Category.objects.all(), required=False,
#                                       help_text="Optional: count only one category.")
#     note = forms.CharField(max_length=255, required=False)

#     def __init__(self, *args, user, **kwargs):
#         super().__init__(*args, **kwargs)
#         self.fields["warehouse"].queryset = allowed_warehouses(user)


class CountForm(BootstrapFormMixin, forms.Form):

    store = forms.ModelChoiceField(
        queryset=Store.objects.none(),
        label="Store"
    )

    warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.none(),
        label="Warehouse",
        widget=WarehouseSelect()
    )

    category = forms.ModelChoiceField(
        queryset=Category.objects.all(),
        required=False,
        help_text="Optional: count only one category."
    )

    note = forms.CharField(
        max_length=255,
        required=False
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)

        stores = Store.objects.filter(is_active=True)
        warehouses = allowed_warehouses(user)

        user_store_id = scoped_store_id(user)

        if user_store_id:
            stores = stores.filter(pk=user_store_id)

        self.fields["store"].queryset = stores

        data = self.data if self.is_bound else self.initial
        store_id = data.get("store")

        if self.is_bound:
            self.fields["warehouse"].queryset = (
                warehouses.filter(store_id=store_id)
                if store_id else warehouses.none()
            )
        else:
            self.fields["warehouse"].queryset = warehouses

    def clean(self):
        cleaned_data = super().clean()

        store = cleaned_data.get("store")
        warehouse = cleaned_data.get("warehouse")

        if store and warehouse:
            if warehouse.store_id != store.pk:
                self.add_error(
                    "warehouse",
                    "The selected warehouse does not belong to this store."
                )

        return cleaned_data
