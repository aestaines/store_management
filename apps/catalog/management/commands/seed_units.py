from django.core.management.base import BaseCommand

from apps.catalog.seeding import seed_units


class Command(BaseCommand):
    help = "Create the standard units of measurement and general conversions (kg-g, L-mL, dozen-piece). Safe to repeat."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Units ready ({seed_units()} new)."))
