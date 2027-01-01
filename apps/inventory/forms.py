from decimal import Decimal

from django import forms

from apps.catalog.models import Category, ProductVariant
from apps.catalog.widgets import VariantPickerWidget
from apps.core.forms import BootstrapFormMixin
from apps.stores.models import Warehouse, Store

from apps.accounts.tenant_access import tenant_stores, tenant_warehouses

from .models import StockMovement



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

class AdjustmentLine(BootstrapFormMixin, forms.Form):
    ACTIONS = [
        ("add", "Add stock (found items / correction)"),
        ("remove", "Remove stock (correction)"),
        ("damaged", "Damaged goods"),
        ("expired", "Expired goods"),
    ]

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

    def clean(self):
        data = super().clean()

        variant = data.get("variant")
        qty = data.get("quantity")

        if variant and qty is not None:
            if not variant.product.base_unit.allow_decimal and qty != qty.to_integral_value():
                self.add_error(
                    "quantity",
                    f"{variant.product.base_unit.name} cannot be split; enter a whole number."
                )

            if (
                data.get("action") == "add"
                and variant.product.requires_expiry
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



class AdjustForm(AdjustmentLine):
    field_order = ["store", "warehouse", "variant", "action", "quantity", "batch_number", "expiry_date", "note"]

    store = forms.ModelChoiceField(
        queryset=Store.objects.none(),
        label="Store"
    )

    warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.none(),
        label="Warehouse",
        widget=WarehouseSelect()
    )

    def __init__(self, *args, user, workspace=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["store"].queryset = tenant_stores(user, workspace_business=getattr(workspace, "business_id", None))
        self.fields["warehouse"].queryset = tenant_warehouses(user, workspace_business=getattr(workspace, "business_id", None))
        stores = self.fields["store"].queryset
        if self.is_bound:
            selected = str(self.data.get(self.add_prefix("store"), ""))
            stores = stores.filter(pk=selected) if selected.isascii() and selected.isdecimal() and len(selected) <= 19 else stores.none()
        field = self.fields["variant"]
        field.queryset = field.queryset.filter(product__business_entity_id__in=stores.values("business_entity_id"))
        field.widget.variant_queryset = field.queryset

    def clean(self):
        data = super().clean()
        store = data.get("store")
        warehouse = data.get("warehouse")
        if store and warehouse:
            if warehouse.store_id != store.pk:
                self.add_error(
                    "warehouse",
                    "The selected warehouse does not belong to the selected store."
                )

        return data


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

    def __init__(self, *args, user, workspace=None, **kwargs):
        super().__init__(*args, **kwargs)

        # Authorized stores and warehouses
        stores = tenant_stores(user, workspace_business=getattr(workspace, "business_id", None))
        warehouses = tenant_warehouses(user, workspace_business=getattr(workspace, "business_id", None))
        for prefix in ("from", "to"):
            self.fields[f"{prefix}_store"].queryset = stores
            self.fields[f"{prefix}_warehouse"].queryset = warehouses

    def clean(self):
        cleaned_data = super().clean()

        from_store = cleaned_data.get("from_store")
        to_store = cleaned_data.get("to_store")

        from_warehouse = cleaned_data.get("from_warehouse")
        to_warehouse = cleaned_data.get("to_warehouse")

        if from_store and to_store and from_store.business_entity_id != to_store.business_entity_id:
            self.add_error("to_store", "Transfers must stay within one business.")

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


class CountForm(BootstrapFormMixin, forms.Form):
    counting_mode = forms.ChoiceField(
        choices=(("blind", "Blind count"), ("visible", "Show expected quantities")),
        required=False, initial="blind", help_text="Blind counts hide expected balances during entry.",
    )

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

    def __init__(self, *args, user, workspace=None, **kwargs):
        super().__init__(*args, **kwargs)

        if not workspace:
            self.fields.pop("counting_mode")
        self.order_fields(["store", "warehouse", "category", "counting_mode", "note"])
        self.fields["store"].queryset = tenant_stores(user, workspace_business=getattr(workspace, "business_id", None))
        self.fields["warehouse"].queryset = tenant_warehouses(user, workspace_business=getattr(workspace, "business_id", None))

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
