"""Local, repeatable Store Management sample data for one existing location."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.catalog.business_seed import (
    Item, MARK, PRODUCTS, SUPPLIERS, apply_plan, plan, target,
)
from apps.catalog.ean import check_digit
from apps.catalog.models import ProductVariant, UnitConversion
from apps.catalog.seed_data.taxonomy import GENERAL_CONVERSIONS
from apps.catalog.services import ConversionError, conversion_factor
from apps.expenses.models import Expense, ExpenseCategory
from apps.inventory.services import StockError
from apps.promotions.models import Promotion
from apps.purchases.models import PurchaseOrder, PurchaseOrderItem
from apps.purchases.services import recalculate
from apps.suppliers.models import Supplier


def samples(count):
    for index in range(count):
        cycle, offset = divmod(index, len(PRODUCTS))
        category, sub, brand, name, abbr, price, expiry = PRODUCTS[offset]
        if cycle:
            name += f" · Sample {cycle + 1}"
        n = index + 1
        prefix = f"208{n:09d}"
        row = (category, sub, brand, "[SM] " + name, abbr, price, expiry)
        yield Item(f"SM-{n:04d}", prefix + check_digit(prefix), 4 if n % 17 == 0 else 24, row)


def conversion_plan(refs):
    pending = []
    for source, dest, factor in GENERAL_CONVERSIONS:
        a, b = refs.get(("unit", source)), refs.get(("unit", dest))
        if a and b:
            try:
                actual = conversion_factor(a, b)
            except ConversionError:
                pass
            else:
                if actual != factor:
                    raise CommandError(f"Conflicting conversion for {a} to {b}.")
                continue
        pending.append((source, dest, factor))
    return pending


def examples(business, branch, warehouse):
    today = timezone.localdate()
    supplier = Supplier.objects.get(business_entity=business, name=SUPPLIERS[0], notes=MARK, is_active=True)
    variant = ProductVariant.objects.select_related("product__purchase_unit", "product__base_unit").get(
        product__business_entity=business, sku="SM-0001", product__description=MARK)
    product = variant.product
    unit = product.unit_for_purchase
    order = PurchaseOrder.objects.create(
        supplier=supplier, warehouse=warehouse, order_date=today, expected_date=today + timedelta(days=3),
        notes="Store Management demo · draft for receiving practice")
    order.number = f"SMPO-{order.pk}"
    PurchaseOrderItem.objects.create(
        purchase_order=order, variant=variant, unit=unit, quantity=2,
        unit_cost=variant.cost_price * conversion_factor(unit, product.base_unit, product))
    recalculate(order)
    order.save()
    promotion = Promotion.objects.create(
        business_entity=business, name="[SM] Rice special", description=MARK,
        discount_type=Promotion.DiscountType.PERCENT, discount_value=5,
        starts_on=today, ends_on=today + timedelta(days=14), is_active=False)
    promotion.stores.add(branch)
    promotion.products.add(product)


class Command(BaseCommand):
    help = "Preview Store Management minimart data. Use --apply only on a local development database."

    def add_arguments(self, parser):
        parser.add_argument("--business-code", required=True)
        parser.add_argument("--store-code", required=True)
        parser.add_argument("--warehouse-code", help="Otherwise use the active default warehouse")
        parser.add_argument("--database-name", required=True)
        parser.add_argument("--products", type=int, default=1000)
        parser.add_argument("--expense-category", help="Optional existing active category for one PHP 150 demo expense")
        parser.add_argument("--apply", action="store_true")

    def handle(self, **opts):
        write = opts["apply"]
        db = connection.settings_dict
        if str(db["NAME"]) != opts["database_name"]:
            raise CommandError("Database name does not match.")
        if not 1 <= opts["products"] <= 1000:
            raise CommandError("Choose between 1 and 1000 products.")
        if not opts["store_code"].strip() or not opts["business_code"].strip():
            raise CommandError("Business and branch codes are required.")
        if write and not (
            settings.DEBUG is True and settings.APP_ENV in {"development", "test"}
            and connection.vendor == "mysql" and connection.features.has_select_for_update
            and str(db.get("HOST") or "").strip().lower() in {"", "localhost", "127.0.0.1", "::1"}
        ):
            raise CommandError("Apply requires a local MySQL or MariaDB development/test database with DEBUG enabled.")
        try:
            with transaction.atomic():
                report = self.process(dict(opts, business_name=None), write)
        except (IntegrityError, StockError, ConversionError) as exc:
            raise CommandError("Seed aborted. Check catalog identifiers and inventory setup. No changes committed.") from exc
        self.stdout.write(report)
        self.stdout.write("Seed committed." if write else "Preview only. No changes made.")

    def process(self, opts, write):
        business, branch, warehouse = target(opts, lock=write)
        count = opts["products"]
        pending, refs, missing, contacts = plan(business, warehouse, count, store_items=samples(count))
        rules = conversion_plan(refs)
        first = any(item.sku == "SM-0001" for item in pending)
        if first and (Promotion.objects.filter(business_entity=business, name="[SM] Rice special").exists()
                      or Supplier.objects.filter(business_entity=business, name=SUPPLIERS[0], is_active=False).exists()):
            raise CommandError("Demo promotion already exists or demo supplier is inactive.")
        expense = None
        if opts["expense_category"]:
            expense = ExpenseCategory.objects.filter(business_entity=business, name=opts["expense_category"], is_active=True).first()
            if not expense:
                raise CommandError("Specify an existing active expense category.")
            if Expense.objects.filter(store=branch, description="[SM] Demo delivery expense").exists():
                expense = None
        report = (
            f"Database {opts['database_name']} | {business.business_name or business.registered_name} "
            f"[{business.code}] / {branch.name} [{branch.code}] / {warehouse.name} [{warehouse.code}]\n"
            f"New catalog definitions {len(missing)}, general conversions {len(rules)}, contacts {len(contacts)}\n"
            f"New products and opening movements {len(pending)}, retained {count - len(pending)}, "
            f"expiry batches {sum(bool(item.row[-1]) for item in pending)}\n"
            f"New draft orders {int(first)}, inactive promotions {int(first)}, PHP 150 expenses {int(bool(expense))}"
        )
        if write:
            apply_plan(business, warehouse, pending, refs, missing, contacts)
            for source, dest, factor in rules:
                UnitConversion.objects.create(from_unit=refs["unit", source], to_unit=refs["unit", dest], factor=factor)
            if first:
                examples(business, branch, warehouse)
            if expense:
                Expense.objects.create(store=branch, category=expense, amount=Decimal("150.00"),
                                       expense_date=timezone.localdate(), description="[SM] Demo delivery expense")
        return report
