from django.core.management.base import BaseCommand
from apps.catalog.models import Category, Brand, UnitOfMeasurement, Product, UnitConversion


class Command(BaseCommand):
    help = "Report catalog ownership and shared references without changing data."

    def handle(self, *args, **options):
        self.stdout.write(f"Products without business: {Product.objects.filter(business_entity__isnull=True).count()}")
        for model, fields in (
            (Category, ("category",)),
            (Brand, ("brand",)),
            (UnitOfMeasurement, ("base_unit", "purchase_unit", "selling_unit")),
        ):
            self.stdout.write(f"{model.__name__}: {model.objects.count()} records")
            self.stdout.write(f"  Unowned: {model.objects.filter(business_entity__isnull=True).count()}")
            owners = {}
            for field in fields:
                rows = Product.objects.exclude(**{field: None}).values_list(
                    field + "_id", "business_entity_id"
                ).distinct()
                for reference, business in rows.iterator():
                    owners.setdefault(reference, set()).add(business)
            self.stdout.write(f"  Shared across product scopes: {sum(len(v) > 1 for v in owners.values())}")
            self.stdout.write(f"  Referenced by products: {len(owners)}")
            mismatches = sum(
                any(business != owner for business in owners.get(pk, ()))
                for pk, owner in model.objects.exclude(business_entity__isnull=True).values_list("pk", "business_entity_id")
            )
            self.stdout.write(f"  Owned references with mismatched product scope: {mismatches}")
        self.stdout.write(f"General conversions: {UnitConversion.objects.filter(product__isnull=True).count()}")
        self.stdout.write("Read-only report. Other module references require separate review.")
