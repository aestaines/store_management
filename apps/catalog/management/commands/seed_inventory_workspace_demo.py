"""Seed explicitly selected local ERP inventory demo data.

Preview is read-only. --apply requires local MySQL/MariaDB, DEBUG, an explicit
development/test environment, and the exact database name. Never changes
existing users, memberships, positions, grants, subscriptions or POS settings.
"""

from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.models import Q

from apps.accounts.business_access import business_administration_role
from apps.accounts.models import UserStoreAssignment
from apps.catalog.models import Category, Product, ProductVariant, UnitOfMeasurement
from apps.core.entitlements import module_status
from apps.core.models import PageRoute, RegisteredPage, ResourceCapability
from apps.core.transaction_security import coordinated_business_transaction
from apps.inventory.models import StockLevel, StockMovement
from apps.inventory.services import post_movement
from apps.stores.models import BusinessEntity, Store, Warehouse

MARKER = "AESBizNiz workspace inventory demo v1"
REFERENCE_TYPE = "erp_workspace_demo"
CATEGORY_CODE = "ERPDMO"
CATEGORY_NAME = "ERP Demo Products"
UNIT_ABBR = "dpc"
UNIT_NAME = "ERP Demo Piece"
MODULE = "aes.retail.inventory"

# Fictional retail products, with illustrative prices in local currency.
PRODUCTS = (
    ("Rice 1 kg", "58.00"),
    ("White sugar 1 kg", "82.00"),
    ("Cooking oil 500 ml", "76.00"),
    ("Canned sardines 155 g", "28.00"),
    ("Canned tuna 155 g", "39.00"),
    ("Instant noodles chicken", "15.00"),
    ("Instant noodles beef", "16.00"),
    ("Coffee sachet", "12.00"),
    ("Powdered milk sachet", "24.00"),
    ("Chocolate drink sachet", "14.00"),
    ("Bottled water 500 ml", "18.00"),
    ("Orange juice 250 ml", "26.00"),
    ("Biscuits 30 g", "10.00"),
    ("Crackers 25 g", "9.00"),
    ("Potato snack 30 g", "17.00"),
    ("Bath soap 90 g", "36.00"),
    ("Shampoo sachet", "8.00"),
    ("Toothpaste 50 g", "45.00"),
    ("Dishwashing liquid 250 ml", "38.00"),
    ("Laundry detergent 90 g", "16.00"),
)


def quantity_for(index, base):
    if index == 19:
        return Decimal("3")
    if index == 20:
        return Decimal("0")
    return Decimal(base + (index - 1) * 2)


def find_category():
    rows = list(Category.objects.filter(Q(code=CATEGORY_CODE) | Q(name=CATEGORY_NAME))[:2])
    if not rows:
        return None
    if len(rows) != 1 or (
        rows[0].code != CATEGORY_CODE or rows[0].name != CATEGORY_NAME or not rows[0].is_active
    ):
        raise CommandError("Demo category conflicts with an existing category. Nothing overwritten.")
    return rows[0]


def find_unit():
    rows = list(UnitOfMeasurement.objects.filter(Q(abbreviation=UNIT_ABBR) | Q(name=UNIT_NAME))[:2])
    if not rows:
        return None
    if len(rows) != 1 or (
        rows[0].abbreviation != UNIT_ABBR or rows[0].name != UNIT_NAME
        or rows[0].allow_decimal or not rows[0].is_active
    ):
        raise CommandError("Demo unit conflicts with an existing unit. Nothing overwritten.")
    return rows[0]


def demo_variant(business, index, label):
    sku = f"ERPDEMO-{index:03d}"
    name = f"[DEMO B{business.pk}] {label}"
    row = ProductVariant.objects.filter(
        business_key=business.pk,
        sku=sku,
    ).select_related("product").first()
    if row:
        if (
            row.product.business_entity_id != business.pk
            or row.product.description != MARKER
            or not row.is_default
        ):
            raise CommandError(f"SKU {sku} conflicts with non-demo data. Nothing overwritten.")
    elif Product.objects.filter(business_entity_id=business.pk, name=name).exists():
        raise CommandError(f"Demo product {name} exists without its expected SKU.")
    return row, sku, name


def choose_warehouse(branch, warehouse_id, ensure):
    active = Warehouse.objects.filter(store_id=branch.pk, is_active=True)
    if warehouse_id is not None:
        warehouse = active.filter(pk=warehouse_id).first()
        if warehouse is None:
            raise CommandError("Warehouse must be active and belong to the selected branch.")
        return warehouse
    warehouse = active.filter(is_default=True).first()
    if warehouse is not None:
        return warehouse
    rows = list(active.order_by("pk")[:2])
    if len(rows) == 1:
        return rows[0]
    if len(rows) > 1:
        raise CommandError("Multiple active warehouses; specify --warehouse-id.")
    if not ensure:
        raise CommandError("No active warehouse. Use --ensure-warehouse to create one for this demo.")
    code = f"ERPDEMO-{branch.pk}"
    if Warehouse.objects.filter(
        Q(code=code) | Q(name="ERP Demo Stockroom"), store_id=branch.pk,
    ).exists():
        raise CommandError("Demo warehouse identifier is already used. Nothing overwritten.")
    return None


def already_has_stock(warehouse, variant):
    if warehouse is None or variant is None:
        return False
    # Never top up consumed stock or replace any existing opening/ledger data.
    return (
        StockMovement.objects.filter(warehouse=warehouse, variant=variant).exists()
        or StockLevel.objects.filter(warehouse=warehouse, variant=variant).exists()
    )


class Command(BaseCommand):
    help = "Preview or create 20 tenant-scoped demo products and opening stock."

    def add_arguments(self, parser):
        parser.add_argument("--business-id", type=int, required=True)
        parser.add_argument("--branch-id", type=int, required=True)
        parser.add_argument("--database-name", required=True)
        parser.add_argument("--warehouse-id", type=int)
        parser.add_argument("--opening-quantity", type=int, default=50)
        parser.add_argument("--ensure-warehouse", action="store_true")
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **opts):
        # Never expose DATABASES settings (which may contain credentials).
        if str(connection.settings_dict["NAME"]) != opts["database_name"]:
            raise CommandError("Database name does not match --database-name.")
        if any(
            value is not None and not 0 < value < 2**63
            for value in (opts["business_id"], opts["branch_id"], opts["warehouse_id"])
        ):
            raise CommandError("Invalid business, branch, or warehouse identifier.")
        if not 1 <= opts["opening_quantity"] <= 1000000:
            raise CommandError("Opening quantity must be between 1 and 1,000,000.")

        if opts["apply"]:
            host = str(connection.settings_dict.get("HOST") or "").strip().lower()
            if (
                settings.DEBUG is not True
                or getattr(settings, "APP_ENV", None) not in {"development", "test"}
                or connection.vendor != "mysql"
                or host not in {"", "localhost", "127.0.0.1", "::1"}
                or not connection.features.has_select_for_update
            ):
                raise CommandError(
                    "Writes require local MySQL/MariaDB and an existing development/test debug configuration. "
                    "Do not relax production settings to run this command."
                )
            with coordinated_business_transaction(opts["business_id"]) as business:
                report = self.process(business, opts, write=True)
            self.stdout.write(self.style.SUCCESS("Demo seed committed."))
        else:
            business = BusinessEntity.objects.filter(pk=opts["business_id"], is_active=True).first()
            if business is None:
                raise CommandError("Selected business is unavailable.")
            report = self.process(business, opts, write=False)
            self.stdout.write(self.style.WARNING("PREVIEW ONLY — no database records changed."))

        for line in report:
            self.stdout.write(line)

    def process(self, business, opts, *, write):
        branch_query = Store.objects.filter(
            pk=opts["branch_id"], business_entity_id=business.pk, is_active=True,
        )
        if write:
            branch_query = branch_query.select_for_update()
        branch = branch_query.first()
        if branch is None:
            raise CommandError("Branch is inactive or does not belong to the selected business.")

        owner = business.primary_owner
        if (
            owner is None or not owner.is_active or owner.is_staff or owner.is_superuser
            or business_administration_role(owner, business.pk) != "owner"
        ):
            raise CommandError("Business needs a valid active primary owner before demo seeding.")

        warehouse = choose_warehouse(branch, opts["warehouse_id"], opts["ensure_warehouse"])
        warehouse_will_create = warehouse is None
        category = find_category()
        unit = find_unit()
        rows = [
            (index, label, Decimal(price), *demo_variant(business, index, label))
            for index, (label, price) in enumerate(PRODUCTS, 1)
        ]

        if write:
            if warehouse is None:
                warehouse = Warehouse.objects.create(
                    store=branch, name="ERP Demo Stockroom", code=f"ERPDEMO-{branch.pk}",
                    kind=Warehouse.Kind.BACKROOM,
                    is_default=not Warehouse.objects.filter(store_id=branch.pk).exists(),
                    is_active=True,
                )
            else:
                warehouse = Warehouse.objects.select_for_update().filter(
                    pk=warehouse.pk, store_id=branch.pk, is_active=True,
                ).first()
                if warehouse is None:
                    raise CommandError("Selected warehouse changed.")
            if category is None:
                category, _ = Category.objects.get_or_create(
                    code=CATEGORY_CODE, defaults={"name": CATEGORY_NAME},
                )
                category = find_category()
            if unit is None:
                unit, _ = UnitOfMeasurement.objects.get_or_create(
                    abbreviation=UNIT_ABBR, defaults={"name": UNIT_NAME, "allow_decimal": False},
                )
                unit = find_unit()

        created = retained = opening = skipped = zero = 0
        for index, label, price, variant, sku, name in rows:
            if variant is None:
                created += 1
                if write:
                    product = Product.objects.create(
                        business_entity=business, name=name, description=MARKER,
                        category=category, base_unit=unit,
                        reorder_level=10, min_stock_level=5,
                    )
                    variant = ProductVariant.objects.create(
                        product=product, sku=sku, name="Standard", is_default=True,
                        selling_price=price,
                        cost_price=(price * Decimal("0.80")).quantize(Decimal("0.0001")),
                    )
            else:
                retained += 1

            qty = quantity_for(index, opts["opening_quantity"])
            if qty == 0:
                zero += 1
                continue
            if already_has_stock(warehouse, variant):
                skipped += 1
                continue
            if variant is not None and (
                not variant.is_active or not variant.product.is_active
                or variant.product.track_batches or variant.product.track_expiry
            ):
                raise CommandError(f"Demo SKU {sku} changed; will not create opening stock.")
            opening += 1
            if write:
                post_movement(
                    warehouse=warehouse, variant=variant, quantity=qty,
                    movement_type=StockMovement.Type.OPENING,
                    unit_cost=variant.cost_price, allow_negative=False,
                    reference_type=REFERENCE_TYPE, reference_id="v1",
                    reference_label="ERP workspace demo opening", note=MARKER,
                    user=None,  # accurately identify a management-command seed, not an impersonated user
                )

        owner_assigned = UserStoreAssignment.objects.filter(
            user_id=owner.pk, store_id=branch.pk, is_active=True,
        ).exists()
        status = module_status(
            business_id=business.pk, key=MODULE, branch_id=branch.pk, operator_id=owner.pk,
        )
        page_active = RegisteredPage.objects.filter(
            pk="inventory.overview", module_id=MODULE, is_active=True,
        ).exists()
        route_present = PageRoute.objects.filter(
            route_name="inventory:overview", slug="", page_id="inventory.overview",
        ).exists()
        capability_active = ResourceCapability.objects.filter(
            resource__module_id=MODULE, resource__code="stock", action__code="view",
            is_active=True, resource__is_active=True, action__is_active=True,
        ).exists()
        action = "Created" if write else "Would create"
        warehouse_text = (
            f"{warehouse.name} (ID {warehouse.pk})" if warehouse is not None
            else "ERP Demo Stockroom (would create)"
        )
        return [
            f"Database: {opts['database_name']}",
            f"Business: {business.registered_name} (ID {business.pk})",
            f"Branch: {branch.name} (ID {branch.pk})",
            f"Warehouse: {warehouse_text}",
            f"New warehouse: {'yes' if warehouse_will_create else 'no'}",
            f"{action} products: {created}; retained products: {retained}",
            f"{action} opening ledger entries: {opening}; existing stock/ledger skipped: {skipped}; zero-stock demo products: {zero}",
            f"First SKU ERPDEMO-001 opening quantity for a new location: {opts['opening_quantity']}",
            f"Primary owner assigned to branch: {owner_assigned}",
            f"Inventory entitled: {status.entitled}; ready: {status.ready}; reason: {status.reason}; missing: {status.missing}",
            f"Stock overview page active: {page_active}; route registered: {route_present}; view capability active: {capability_active}",
            "No accounts, permissions, subscriptions or existing business records were changed.",
        ]
