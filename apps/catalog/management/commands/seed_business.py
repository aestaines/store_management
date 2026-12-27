from contextlib import nullcontext

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from apps.catalog.business_seed import PRODUCTS, apply_plan, plan, target
from apps.inventory.services import StockError
from apps.suppliers.models import Supplier


class Command(BaseCommand):
    help = "Preview minimart samples for an existing business. No writes unless --apply is supplied."

    def add_arguments(self, parser):
        business = parser.add_mutually_exclusive_group(required=True)
        business.add_argument("--business-code")
        business.add_argument("--business-name", help="Exact registered or trading name")
        parser.add_argument("--store-code", help="Required if multiple branches are active")
        parser.add_argument("--warehouse-code", help="Defaults to the active default warehouse")
        parser.add_argument("--limit", type=int, default=len(PRODUCTS))
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true", help="Read-only validation (default)")
        mode.add_argument("--apply", action="store_true", help="Write the validated sample set")

    def handle(self, **options):
        write = options["apply"]
        limit = options["limit"]
        if not 1 <= limit <= len(PRODUCTS):
            raise CommandError(f"Limit must be between 1 and {len(PRODUCTS)}.")
        try:
            with transaction.atomic() if write else nullcontext():
                business, branch, warehouse = target(options, lock=write)
                self.stdout.write(f"{business.registered_name} [{business.code}] / "
                                  f"{branch.name} [{branch.code}] / {warehouse.name} [{warehouse.code}]")
                pending, refs, missing, contacts = plan(business, warehouse, limit)
                suppliers = sum(model is Supplier for model, _ in contacts)
                self.stdout.write(f"Products to create {len(pending)} / already seeded {limit - len(pending)}")
                self.stdout.write(f"Opening movements {len(pending)} / expiry batches {sum(bool(i.row[-1]) for i in pending)}")
                self.stdout.write(f"Suppliers {suppliers} / customers {len(contacts) - suppliers}")
                self.stdout.write(f"New business categories, subcategories, brands and units combined {len(missing)}")
                if pending:
                    self.stdout.write(f"SKU range {pending[0].sku} to {pending[-1].sku}")
                if write:
                    apply_plan(business, warehouse, pending, refs, missing, contacts)
        except (IntegrityError, StockError) as exc:
            raise CommandError("Seed aborted and rolled back. Check identifiers and stock setup.") from exc
        self.stdout.write(self.style.SUCCESS("Sample data applied." if write else "Dry run complete. No changes made."))
