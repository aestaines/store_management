from django.core.management.base import BaseCommand

from apps.catalog.seeding import seed_brands, seed_products


class Command(BaseCommand):
    help = ("Create 270+ illustrative sample products with barcodes and opening stock. "
            "Prices are made-up examples, not supplier quotations. Existing SKUs are skipped.")

    def handle(self, *args, **options):
        seed_brands()
        created = seed_products()
        self.stdout.write(self.style.SUCCESS(f"Sample products ready ({created} new). Prices are illustrative only."))
