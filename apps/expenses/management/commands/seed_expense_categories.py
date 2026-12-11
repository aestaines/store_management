from django.core.management.base import BaseCommand

from apps.expenses.models import DEFAULT_CATEGORIES, ExpenseCategory


class Command(BaseCommand):
    help = "Create the standard expense categories. Safe to run repeatedly."

    def handle(self, *args, **options):
        created = sum(ExpenseCategory.objects.get_or_create(name=n)[1] for n in DEFAULT_CATEGORIES)
        self.stdout.write(self.style.SUCCESS(f"Expense categories ready ({created} new)."))
