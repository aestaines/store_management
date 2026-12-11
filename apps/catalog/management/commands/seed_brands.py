from django.core.management.base import BaseCommand

from apps.catalog.seeding import seed_brands


class Command(BaseCommand):
    help = "Create common Philippine grocery brands. Safe to repeat."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Brands ready ({seed_brands()} new)."))
