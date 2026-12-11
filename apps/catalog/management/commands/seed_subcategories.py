from django.core.management.base import BaseCommand

from apps.catalog.seeding import seed_subcategories


class Command(BaseCommand):
    help = "Create the subcategories (and the categories they belong to if missing). Safe to repeat."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"Subcategories ready ({seed_subcategories()} in total)."))
