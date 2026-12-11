from django.core.management.base import BaseCommand

from apps.catalog.models import Subcategory
from apps.catalog.seeding import seed_categories


class Command(BaseCommand):
    help = "Create the 16 retail categories and their subcategories. Safe to repeat."

    def handle(self, *args, **options):
        new = seed_categories()
        self.stdout.write(self.style.SUCCESS(f"Categories ready ({new} new); {Subcategory.objects.count()} subcategories in total."))
