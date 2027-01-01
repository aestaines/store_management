"""Reviewed in-place upgrade of an existing Expenses page without altering grants."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from apps.core.action_registry import EXPENSES
from apps.core.models import PageRoute, RegisteredModule, RegisteredPage
from apps.core.page_action_registry import page_for_action
from apps.core.page_registry import page_for_route
from apps.core.route_action_registry import ROUTE_ACTIONS

PAGE = "business.expenses"
BASE = frozenset({
    "expenses:expense_list", "expenses:expense_create", "expenses:expense_edit",
    "expenses:expense_delete", "expenses:expense_receipt",
})
# Only these exact selectors and method/action contracts have been reviewed.
REQUESTS = {
    "expenses:request_list": {"GET": "view", "HEAD": "view"},
    "expenses:request_submit": {"POST": "create"},
}


class Command(BaseCommand):
    help = "Preview or register the two reviewed expense request routes on an existing Expenses page."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        apply = options["apply"]
        known = BASE | set(REQUESTS)
        modules = RegisteredModule.objects.filter(pk=EXPENSES)
        pages = RegisteredPage.objects.filter(pk=PAGE, module_id=EXPENSES)
        routes = PageRoute.objects.filter(Q(page_id=PAGE) | Q(route_name__in=known)).order_by("pk")
        if apply:
            # Same module-before-page lock order as ordinary registry synchronization.
            modules = modules.select_for_update()
            pages = pages.select_for_update()
            routes = routes.select_for_update()
        if not modules.first() or not pages.first():
            raise CommandError("Expected an existing Expenses page. For a fresh database use sync_page_registry.")

        existing = set()
        for row in routes:
            if row.page_id != PAGE or row.slug or row.route_name not in known:
                raise CommandError("Unexpected route ownership or selector for " + row.route_name)
            existing.add(row.route_name)
        if not BASE.issubset(existing):
            raise CommandError("Review missing base Expenses routes before upgrading requests.")

        for name, methods in REQUESTS.items():
            page = page_for_route(name)
            expected = {method: f"{EXPENSES}.records.{code}" for method, code in methods.items()}
            actual = {method: contract.key for (route, method), contract in ROUTE_ACTIONS.items() if route == name}
            if (not page or page.key != PAGE or page.module != EXPENSES or page.slug
                    or actual != expected or any(page_for_action(key) != PAGE for key in expected.values())):
                raise CommandError("Expense request permission mapping changed for " + name)

        pending = sorted(set(REQUESTS) - existing)
        for name in pending:
            self.stdout.write(("Register " if apply else "Would register ") + name)
            if apply:
                PageRoute.objects.create(page_id=PAGE, route_name=name, slug="")
        self.stdout.write(f"{'Applied' if apply else 'Preview'} {len(pending)} expense request route(s). "
                          "No grants or activation changed.")
