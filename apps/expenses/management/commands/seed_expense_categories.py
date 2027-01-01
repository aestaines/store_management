from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.expenses.models import DEFAULT_CATEGORIES, ExpenseCategory
from apps.stores.models import BusinessEntity


class Command(BaseCommand):
    help = "Seed standard categories for one business code, or legacy unassigned stores without --business."

    def add_arguments(self, parser):
        parser.add_argument("--business", help="Business code, for example MART")

    @transaction.atomic
    def handle(self, *args, **options):
        business = None
        if options["business"] is not None:
            try:
                business = BusinessEntity.objects.get(code=options["business"].strip(), is_active=True)
            except BusinessEntity.DoesNotExist:
                raise CommandError("Active business code not found.")
        created = sum(ExpenseCategory.objects.get_or_create(
            business_entity=business, name=name,
        )[1] for name in DEFAULT_CATEGORIES)
        label = business.code if business else "legacy unassigned stores"
        self.stdout.write(self.style.SUCCESS(f"Expense categories ready for {label} ({created} new)."))
