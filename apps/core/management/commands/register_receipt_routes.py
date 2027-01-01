"""Upgrade an existing Transactions page without changing its grants or activation."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.action_registry import SALES
from apps.core.models import PageRoute, RegisteredPage
from apps.core.page_action_registry import page_for_action
from apps.core.page_registry import page_for_route
from apps.core.route_action_registry import action_for_route

PAGE = "sales.transactions"
BASE = {"sales:sale_list", "sales:sale_detail"}
COPIES = {
    "sales:receipt_copy": ("GET", "receipt_view"),
    "sales:receipt_reprint": ("POST", "reprint"),
    "sales:invoice_pdf": ("POST", "invoice_pdf"),
}


class Command(BaseCommand):
    help = "Register reviewed receipt routes for an active Sales Transactions page."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        apply = options["apply"]
        pages = RegisteredPage.objects.filter(pk=PAGE, module_id=SALES, is_active=True)
        routes = PageRoute.objects.filter(route_name__in=BASE.union(COPIES))
        if apply:
            pages = pages.select_for_update()
            routes = routes.select_for_update()
        if not pages.first():
            raise CommandError("Expected an existing active Sales Transactions page.")
        existing = set()
        for row in routes:
            if row.page_id != PAGE or row.slug:
                raise CommandError("Unexpected route ownership or selector for " + row.route_name)
            existing.add(row.route_name)
        if not BASE.issubset(existing):
            raise CommandError("Review missing base Transactions routes before upgrading receipts.")
        for name, (method, code) in COPIES.items():
            page = page_for_route(name)
            contract = action_for_route(name, method)
            expected = f"{SALES}.transactions.{code}"
            if (not page or page.key != PAGE or page.module != SALES or not contract
                    or contract.key != expected or page_for_action(expected) != PAGE):
                raise CommandError("Receipt permission mapping changed for " + name)
        pending = sorted(set(COPIES) - existing)
        for name in pending:
            self.stdout.write(("Register " if apply else "Would register ") + name)
            if apply:
                PageRoute.objects.create(page_id=PAGE, route_name=name, slug="")
        self.stdout.write(f"{'Applied' if apply else 'Preview'} {len(pending)} receipt route(s). No grants changed.")
