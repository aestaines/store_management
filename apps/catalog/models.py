from decimal import Decimal

from django.core.validators import MinValueValidator, RegexValidator
from django.db import models, transaction
from django.db.models import Q

from apps.core.models import TimeStampedModel

code_validator = RegexValidator(r"^[A-Z0-9]{2,6}$", "Use 2 to 6 capital letters or digits.")


class Category(TimeStampedModel):
    require_expiry = models.BooleanField(
        "Require expiry tracking", default=False,
        help_text="Enable batch and expiry tracking for all products in this category. Existing stock dates stay unchanged. Clearing this rule keeps individual tracking settings.")
    business_entity = models.ForeignKey("stores.BusinessEntity", null=True, blank=True,
                                        on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=120)
    code = models.CharField("Code", max_length=6, validators=[code_validator],
                            help_text="Short code used in generated SKUs, e.g. RICE.")
    description = models.CharField(max_length=255, blank=True)
    image = models.ImageField(upload_to="categories/", blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business_entity", "name"], name="catalog_category_name_biz"),
            models.UniqueConstraint(fields=["business_entity", "code"], name="catalog_category_code_biz"),
        ]
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        using = kwargs.get("using") or self._state.db or "default"
        fields = kwargs.get("update_fields")
        with transaction.atomic(using=using):
            super().save(*args, **kwargs)
            if self.require_expiry and (fields is None or "require_expiry" in fields):
                Product.objects.using(using).filter(
                    category_id=self.pk, business_entity_id=self.business_entity_id, made_to_order=False,
                ).exclude(track_expiry=True, track_batches=True).update(track_expiry=True, track_batches=True)


class Subcategory(TimeStampedModel):
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="subcategories")
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category__name", "name"]
        verbose_name_plural = "subcategories"
        constraints = [models.UniqueConstraint(fields=["category", "name"], name="uniq_subcategory_per_category")]

    def __str__(self):
        return self.name


class Brand(TimeStampedModel):
    business_entity = models.ForeignKey("stores.BusinessEntity", null=True, blank=True,
                                        on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=255, blank=True)
    logo = models.ImageField(upload_to="brands/", blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business_entity", "name"], name="catalog_brand_name_biz"),
        ]
        ordering = ["name"]

    def __str__(self):
        return self.name


class UnitOfMeasurement(TimeStampedModel):
    business_entity = models.ForeignKey("stores.BusinessEntity", null=True, blank=True,
                                        on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=50)
    abbreviation = models.CharField(max_length=10)
    allow_decimal = models.BooleanField(
        default=False, help_text="Allow fractional quantities (for example 0.5 kg).",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business_entity", "name"], name="catalog_unit_name_biz"),
            models.UniqueConstraint(fields=["business_entity", "abbreviation"], name="catalog_unit_abbreviation_biz"),
        ]
        ordering = ["name"]
        verbose_name = "unit of measurement"

    def __str__(self):
        return f"{self.name} ({self.abbreviation})"


class UnitConversion(TimeStampedModel):
    """1 `from_unit` equals `factor` x `to_unit`. A conversion tied to a product only applies to it."""

    from_unit = models.ForeignKey(UnitOfMeasurement, on_delete=models.CASCADE, related_name="conversions_from")
    to_unit = models.ForeignKey(UnitOfMeasurement, on_delete=models.CASCADE, related_name="conversions_to")
    factor = models.DecimalField(max_digits=18, decimal_places=6, validators=[MinValueValidator(Decimal("0.000001"))])
    product = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.CASCADE,
                                related_name="unit_conversions")

    class Meta:
        ordering = ["from_unit__name", "to_unit__name"]
        constraints = [
            models.CheckConstraint(condition=Q(factor__gt=0), name="conversion_factor_positive"),
            models.CheckConstraint(condition=~Q(from_unit=models.F("to_unit")), name="conversion_distinct_units"),
        ]

    def __str__(self):
        scope = f" ({self.product.name})" if self.product_id else ""
        return f"1 {self.from_unit.abbreviation} = {self.factor.normalize():f} {self.to_unit.abbreviation}{scope}"


def _sync_product_keys(using, ids):
    for pk, owner in Product.objects.using(using).filter(pk__in=ids).values_list("pk", "business_entity_id"):
        key = owner or 0
        ProductVariant._base_manager.using(using).filter(product_id=pk).exclude(business_key=key).update(business_key=key)
        ProductBarcode._base_manager.using(using).filter(variant__product_id=pk).exclude(business_key=key).update(business_key=key)


class ProductQuerySet(models.QuerySet):
    def update(self, **kwargs):
        if not {"business_entity", "business_entity_id"}.intersection(kwargs):
            return super().update(**kwargs)
        with transaction.atomic(using=self.db):
            ids = list(self.select_for_update().values_list("pk", flat=True))
            changed = super().update(**kwargs)
            _sync_product_keys(self.db, ids)
            return changed


class IdentifierQuerySet(models.QuerySet):
    def update(self, **kwargs):
        if {"product", "product_id", "variant", "variant_id", "business_key"}.intersection(kwargs):
            raise ValueError("Save individual records when changing an identifier's parent.")
        return super().update(**kwargs)

    def bulk_create(self, objs, *args, **kwargs):
        objs = list(objs)
        with transaction.atomic(using=self.db):
            for obj in objs:
                obj.business_key = obj.owner_key(self.db)
            return super().bulk_create(objs, *args, **kwargs)


class Product(TimeStampedModel):
    objects = ProductQuerySet.as_manager()

    class TaxType(models.TextChoices):
        VAT = "vat", "VAT (taxable)"
        EXEMPT = "exempt", "VAT-exempt"
        ZERO = "zero", "Zero-rated"

    business_entity = models.ForeignKey(
        "stores.BusinessEntity", null=True, blank=True, on_delete=models.PROTECT,
        related_name="catalog_products",
    )
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    subcategory = models.ForeignKey(Subcategory, null=True, blank=True, on_delete=models.PROTECT, related_name="products")
    brand = models.ForeignKey(Brand, null=True, blank=True, on_delete=models.PROTECT, related_name="products")
    base_unit = models.ForeignKey(UnitOfMeasurement, on_delete=models.PROTECT, related_name="+",
                                  help_text="Stock is counted in this unit.")
    purchase_unit = models.ForeignKey(UnitOfMeasurement, null=True, blank=True, on_delete=models.PROTECT,
                                      related_name="+", help_text="Unit used on purchase orders (blank = base unit).")
    selling_unit = models.ForeignKey(UnitOfMeasurement, null=True, blank=True, on_delete=models.PROTECT,
                                     related_name="+", help_text="Unit used at the POS (blank = base unit).")
    tax_type = models.CharField(max_length=10, choices=TaxType.choices, default=TaxType.VAT)
    
    
    # Philippine statutory discount eligibility
    is_sc_pwd_20_eligible = models.BooleanField(
        "Eligible for 20% Senior Citizen / PWD discount",
        default=False,
        help_text=(
            "Enable only for products legally qualified for the "
            "20% Senior Citizen / PWD discount."
        ),
    )

    is_bnpc_5_eligible = models.BooleanField(
        "Eligible for 5% BNPC discount",
        default=False,
        help_text=(
            "Enable only for products classified as eligible Basic "
            "Necessities and Prime Commodities under applicable rules."
        ),
    )

    image = models.ImageField(upload_to="products/", blank=True)
    marketing_video_key = models.CharField(max_length=36, blank=True, default="", editable=False)
    featured = models.BooleanField("Featured on POS menu", default=False)
    menu_groups = models.JSONField(default=list, blank=True, editable=False)
    made_to_order = models.BooleanField("Made to order", default=False, help_text=(
        "Record sales without stocking the finished product. Applies to all branches and variants. "
        "Choose at creation. Ingredients are not deducted."))
    min_stock_level = models.DecimalField(max_digits=14, decimal_places=3, default=0, validators=[MinValueValidator(0)])
    reorder_level = models.DecimalField(max_digits=14, decimal_places=3, default=0, validators=[MinValueValidator(0)],
                                        help_text="Flagged as low stock at or below this quantity.")
    track_expiry = models.BooleanField(default=False, help_text="Record an expiry date when receiving stock.")
    track_batches = models.BooleanField(default=False, help_text="Track stock by batch/lot number.")
    is_active = models.BooleanField(default=True, help_text="Untick to archive the product (hidden from the POS).")
    replaces = models.OneToOneField("self", null=True, blank=True, editable=False,
                                    on_delete=models.PROTECT, related_name="replacement_product")
    replacement_completed_at = models.DateTimeField(null=True, blank=True, editable=False)


    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(replaces__isnull=True) | Q(is_active=False) | Q(replacement_completed_at__isnull=False),
                name="catalog_replacement_ready"),
        ]

    def __str__(self):
        return self.name

    @property
    def requires_expiry(self):
        return not self.made_to_order and (self.track_expiry or (
            self.category.business_entity_id == self.business_entity_id and self.category.require_expiry))

    @property
    def requires_batches(self):
        return self.track_batches or self.requires_expiry

    def save(self, *args, **kwargs):
        using = kwargs.get("using") or self._state.db or "default"
        fields = kwargs.get("update_fields")
        with transaction.atomic(using=using):
            if self.category_id and (fields is None or {"category", "category_id", "track_expiry", "track_batches",
                                                        "business_entity", "business_entity_id"}.intersection(fields)):
                mandatory = Category.objects.using(using).select_for_update().filter(
                    pk=self.category_id, business_entity_id=self.business_entity_id
                ).values_list("require_expiry", flat=True).first()
                if self.made_to_order:
                    self.track_batches = self.track_expiry = False
                elif mandatory or self.track_expiry:
                    self.track_expiry = self.track_batches = True
                    if fields is not None:
                        kwargs["update_fields"] = set(fields) | {"track_expiry", "track_batches"}
            adding = self._state.adding
            super().save(*args, **kwargs)
            if not adding and (fields is None or {"business_entity", "business_entity_id"}.intersection(fields)):
                _sync_product_keys(using, [self.pk])

    @property
    def unit_for_sale(self):
        return self.selling_unit or self.base_unit

    @property
    def unit_for_purchase(self):
        return self.purchase_unit or self.base_unit

    @property
    def default_variant(self):
        prefetched = getattr(self, "prefetched_default", None)
        if prefetched is not None:
            return prefetched[0] if prefetched else None
        return self.variants.filter(is_default=True).first()


class ProductVariant(TimeStampedModel):
    """The sellable item. Every product has at least one (its default variant)."""

    pack_mode = models.CharField("Weighing method", max_length=10, blank=True, default="",
        choices=[("", "Both"), ("order", "Weigh to order only"), ("shelf", "Prepacked only")])
    order_minutes = models.PositiveIntegerField("Order label validity (minutes)", null=True, blank=True,
        validators=[MinValueValidator(1)], help_text="Default 120. Shelf stock has no timer.")
    pack_pricing = models.CharField("Package pricing", max_length=10, blank=True, default="",
        choices=[("", "Fixed at packing"), ("current", "Current retail at checkout")])
    prevent_repack = models.BooleanField("Disable reweighing", default=False)
    measure_mode = models.CharField("Selling mode", max_length=10, blank=True, default="",
        choices=[("", "Standard"), ("weight", "Weight (kg / g)"), ("volume", "Volume"), ("length", "Length")],
        help_text="Measured sales require a decimal selling unit. For manual entry only, leave scale fields blank.")
    scale_prefix = models.CharField(max_length=2, blank=True, default="", help_text="In-store EAN-13 prefix, 20–29.")
    scale_plu = models.CharField("Scale PLU", max_length=5, null=True, blank=True, help_text="Five digits, e.g. 00125.")
    scale_value = models.CharField("Scale label value", max_length=6, blank=True, default="",
        choices=[("", "No scale"), ("weight", "Weight in grams"), ("price", "Retail price in centavos")])
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    name = models.CharField(max_length=100, default="Standard", help_text="For example 500ml, Large Red, or a unique variant name.")
    size = models.CharField(max_length=40, blank=True, default="", help_text="Optional customer-facing size, e.g. S, Medium, 36, 500 ml.")
    color = models.CharField(max_length=40, blank=True, default="", help_text="Optional customer-facing color, e.g. Red, Black, White.")
    objects = IdentifierQuerySet.as_manager()
    business_key = models.PositiveBigIntegerField(editable=False)
    sku = models.CharField("SKU", max_length=40)
    cost_price = models.DecimalField("Cost price (per base unit)", max_digits=14, decimal_places=4, default=0,
                                     validators=[MinValueValidator(0)])
    selling_price = models.DecimalField("Selling price (per selling unit)", max_digits=14, decimal_places=2,
                                        validators=[MinValueValidator(0)])
    wholesale_price = models.DecimalField("Wholesale price (per selling unit)", max_digits=14, decimal_places=2,
                                          default=0, validators=[MinValueValidator(0)],
                                          help_text="0 means no separate wholesale price.")
    image = models.ImageField(upload_to="variants/", blank=True)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["product__name", "-is_default", "name"]
        constraints = [
            models.UniqueConstraint(fields=["product", "name"], name="uniq_variant_name_per_product"),
            models.UniqueConstraint(fields=["business_key", "scale_prefix", "scale_plu"], name="unique_business_scale_plu"),
            models.UniqueConstraint(fields=["business_key", "sku"], name="uniq_business_sku"),
        ]

    def owner_key(self, using):
        return Product.objects.using(using).select_for_update().values_list(
            "business_entity_id", flat=True
        ).get(pk=self.product_id) or 0

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if fields and not {"product", "product_id", "business_key"}.intersection(fields):
            return super().save(*args, **kwargs)
        using = kwargs.get("using") or self._state.db or "default"
        with transaction.atomic(using=using):
            self.business_key = self.owner_key(using)
            if fields:
                kwargs["update_fields"] = set(fields) | {"business_key"}
            adding = self._state.adding
            super().save(*args, **kwargs)
            if not adding:
                ProductBarcode._base_manager.using(using).filter(variant_id=self.pk).exclude(
                    business_key=self.business_key
                ).update(business_key=self.business_key)

    def __str__(self):
        return self.display_name

    @property
    def display_name(self):
        return self.product.name if self.is_default else f"{self.product.name} - {self.name}"

    @property
    def primary_barcode(self):
        prefetched = getattr(self, "_prefetched_objects_cache", {}).get("barcodes")
        codes = list(prefetched) if prefetched is not None else list(self.barcodes.all())
        for b in codes:
            if b.is_primary:
                return b.code
        return codes[0].code if codes else ""


class ProductBarcode(TimeStampedModel):
    variant = models.ForeignKey(ProductVariant, on_delete=models.CASCADE, related_name="barcodes")
    objects = IdentifierQuerySet.as_manager()
    business_key = models.PositiveBigIntegerField(editable=False)
    code = models.CharField(max_length=64)
    is_primary = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_primary", "code"]
        constraints = [models.UniqueConstraint(fields=["business_key", "code"], name="uniq_business_barcode")]

    def owner_key(self, using):
        return ProductVariant.objects.using(using).select_for_update().values_list(
            "business_key", flat=True
        ).get(pk=self.variant_id)

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if fields and not {"variant", "variant_id", "business_key"}.intersection(fields):
            return super().save(*args, **kwargs)
        using = kwargs.get("using") or self._state.db or "default"
        with transaction.atomic(using=using):
            self.business_key = self.owner_key(using)
            if fields:
                kwargs["update_fields"] = set(fields) | {"business_key"}
            super().save(*args, **kwargs)

    def __str__(self):
        return self.code


class RecipeIngredient(models.Model):
    """One serving, expressed in the ingredient's inventory base unit."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="recipe")
    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT, related_name="recipe_uses")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    measure_unit = models.ForeignKey(UnitOfMeasurement, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    measure_amount = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    group = models.CharField(max_length=40, blank=True)
    choice = models.CharField(max_length=40, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name="positive_recipe_quantity"),
            models.UniqueConstraint(fields=("product", "variant", "group", "choice"), name="unique_recipe_component"),
        ]
