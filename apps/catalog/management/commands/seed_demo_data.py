import datetime as dt
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import BaseCommand

DEMO_CUSTOMERS = [
    ("Maria Santos", "0917-000-0001", "5"), ("Juan Dela Cruz", "0917-000-0002", "0"), ("Ana Reyes", "0917-000-0003", "0"),
    ("Pedro Garcia", "0917-000-0004", "10"), ("Liza Mendoza", "0917-000-0005", "0"),
]
DEMO_SUPPLIERS = [
    ("Metro Grocers Trading (demo)", "Rosa Aquino", "net15"), ("Luzon Beverage Distributors (demo)", "Ben Cruz", "net30"),
    ("Golden Harvest Farms (demo)", "Lito Ramos", "cod"), ("BrightHome Supplies (demo)", "Gina Tan", "net7"),
]
DEMO_EXPENSES = [("Rent", "Monthly store rent (demo)", "12000"), ("Electricity", "Electric bill (demo)", "3400"),
                 ("Water", "Water bill (demo)", "450"), ("Internet", "Internet subscription (demo)", "1299")]


class Command(BaseCommand):
    help = "Load everything needed to try the system: roles, store, catalogue, sample products, customers, suppliers, expenses."

    def handle(self, *args, **options):
        for name in ("seed_roles", "seed_store", "seed_units", "seed_categories", "seed_subcategories", "seed_brands",
                     "seed_expense_categories", "seed_products"):
            call_command(name, verbosity=0)
        from apps.customers.models import Customer
        from apps.expenses.models import Expense, ExpenseCategory
        from apps.stores.models import Store
        from apps.suppliers.models import Supplier

        for name, phone, discount in DEMO_CUSTOMERS:
            Customer.objects.get_or_create(business_entity=None, name=name, defaults={"phone": phone, "discount_percent": Decimal(discount), "notes": "Demo data"})
        for name, contact, terms in DEMO_SUPPLIERS:
            Supplier.objects.get_or_create(business_entity=None, name=name, defaults={"contact_person": contact, "payment_terms": terms, "notes": "Demo data"})
        store = Store.objects.filter(is_active=True, business_entity__isnull=True).order_by("-is_default", "id").first()
        for category, description, amount in DEMO_EXPENSES:
            Expense.objects.get_or_create(
                description=description, store=store,
                defaults={"category": ExpenseCategory.objects.get(business_entity=None, name=category), "amount": Decimal(amount),
                          "expense_date": dt.date.today().replace(day=1)})
        self.stdout.write(self.style.SUCCESS("Demo data ready. Prices and names are illustrative only."))
