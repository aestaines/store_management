from django.core.management.base import BaseCommand

from apps.stores.models import Store, Warehouse


class Command(BaseCommand):
    help = "Create a default store with a sales floor and back room if no store exists. Safe to repeat."

    def add_arguments(self, parser):
        parser.add_argument("--name", default="My Store")
        parser.add_argument("--code", default="MAIN")

    def handle(self, *args, **options):
        if Store.objects.exists():
            self.stdout.write("A store already exists; nothing to do.")
            return
        code = options["code"].upper()
        store = Store.objects.create(name=options["name"], code=code, is_default=True)
        Warehouse.objects.get_or_create(
            code=f"{code}-FLOOR",
            defaults={"store": store, "name": "Sales Floor", "kind": Warehouse.Kind.FLOOR, "is_default": True},
        )
        Warehouse.objects.get_or_create(
            code=f"{code}-BACK",
            defaults={"store": store, "name": "Back Room", "kind": Warehouse.Kind.BACKROOM},
        )
        self.stdout.write(self.style.SUCCESS(f"Created store '{store.name}' with 2 locations."))
