from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Coalesce

from apps.core.models import TimeStampedModel


class Supplier(TimeStampedModel):
    class Terms(models.TextChoices):
        COD = "cod", "Cash on delivery"
        NET7 = "net7", "Net 7 days"
        NET15 = "net15", "Net 15 days"
        NET30 = "net30", "Net 30 days"
        NET60 = "net60", "Net 60 days"

    business_entity = models.ForeignKey(
        "stores.BusinessEntity", null=True, blank=True, on_delete=models.PROTECT,
        related_name="suppliers",
    )
    business_key = models.GeneratedField(
        expression=Coalesce("business_entity_id", 0, output_field=models.BigIntegerField()),
        output_field=models.PositiveBigIntegerField(), db_persist=True,
    )
    name = models.CharField(max_length=150)
    contact_person = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    address = models.CharField(max_length=255, blank=True)
    tin = models.CharField("Tax ID (TIN)", max_length=30, blank=True)
    payment_terms = models.CharField(max_length=10, choices=Terms.choices, default=Terms.COD)
    notes = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["business_key", "name"], name="uniq_business_supplier")]

    def __str__(self):
        return self.name


class SupplierProduct(TimeStampedModel):
    """A product a supplier can deliver (their catalogue)."""

    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name="catalog_items")
    variant = models.ForeignKey("catalog.ProductVariant", on_delete=models.PROTECT, related_name="supplier_items")
    supplier_sku = models.CharField(max_length=60, blank=True)
    last_cost = models.DecimalField("Usual cost (per purchase unit)", max_digits=14, decimal_places=4, default=0,
                                    validators=[MinValueValidator(0)])
    lead_time_days = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["variant__product__name"]
        constraints = [models.UniqueConstraint(fields=["supplier", "variant"], name="uniq_supplier_variant")]
