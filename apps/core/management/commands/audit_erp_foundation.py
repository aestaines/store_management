"""Aggregate migration diagnostics. Never change grants or infer ownership."""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Exists, F, OuterRef

from apps.accounts.models import (
    BusinessEntityMembership, BusinessEntityStaffMembership, User, UserStoreAssignment,
)
from apps.catalog.models import Product
from apps.customers.models import Customer
from apps.inventory.models import StockTransfer
from apps.organization.models import PersonnelPositionAssignment, ReportingRelationship
from apps.promotions.models import Promotion
from apps.sales.models import Sale, SuspendedSale
from apps.stores.models import BusinessEntity, Store
from apps.suppliers.models import Supplier


def foundation_counts():
    owners = BusinessEntityMembership.objects.filter(
        role=BusinessEntityMembership.Role.OWNER, is_active=True,
    )
    valid_owner = owners.filter(
        business_entity_id=OuterRef("pk"), user_id=OuterRef("primary_owner_id"),
        user__is_active=True,
    )
    assignments = UserStoreAssignment.objects.filter(is_active=True, store__is_active=True)
    primary = assignments.filter(user_id=OuterRef("pk"), store_id=OuterRef("store_id"))
    staff = BusinessEntityStaffMembership.objects.filter(
        is_active=True, lifecycle_status="active", restricted_login=True,
    )
    staff_primary = assignments.filter(
        user_id=OuterRef("user_id"), store_id=OuterRef("user__store_id"),
        store__business_entity_id=OuterRef("business_entity_id"),
        store__business_entity__is_active=True,
    )
    positions = PersonnelPositionAssignment.objects.filter(ended_at__isnull=True)
    transfers = StockTransfer.objects.filter(
        from_warehouse__store__business_entity__isnull=False,
        to_warehouse__store__business_entity__isnull=False,
    )
    findings = {
        "active_businesses_without_valid_owner": BusinessEntity.objects.filter(
            ~Exists(valid_owner), is_active=True,
        ).count(),
        "stale_owner_memberships": owners.exclude(
            user_id=F("business_entity__primary_owner_id"),
        ).count(),
        "branches_without_business": Store.objects.filter(business_entity=None).count(),
        "active_users_with_invalid_selected_branch": User.objects.filter(
            ~Exists(primary), is_active=True, store__isnull=False,
        ).count(),
        "restricted_staff_without_valid_primary": staff.filter(~Exists(staff_primary)).count(),
        "foreign_positions": positions.exclude(
            membership__business_entity_id=F("position__business_entity_id"),
        ).count(),
        "foreign_units": positions.filter(unit__isnull=False).exclude(
            membership__business_entity_id=F("unit__business_entity_id"),
        ).count(),
        "foreign_supervisors": ReportingRelationship.objects.filter(ended_at=None).exclude(
            membership__business_entity_id=F("supervisor__business_entity_id"),
        ).count(),
        "cross_business_transfers": transfers.exclude(
            from_warehouse__store__business_entity_id=F("to_warehouse__store__business_entity_id"),
        ).count(),
        "sales_with_wrong_branch": Sale.objects.exclude(store_id=F("warehouse__store_id")).count(),
        "holds_with_wrong_branch": SuspendedSale.objects.exclude(store_id=F("warehouse__store_id")).count(),
    }
    inventory = {
        "businesses": BusinessEntity.objects.count(),
        "legacy_staff_roles": BusinessEntityStaffMembership.objects.count(),
        "products": Product.objects.count(),
        "customers": Customer.objects.count(),
        "suppliers": Supplier.objects.count(),
        "all_store_promotions": Promotion.objects.filter(stores__isnull=True).count(),
    }
    return {"findings": findings, "inventory": inventory}


class Command(BaseCommand):
    help = "Print read-only ERP migration counts. Zero findings do not certify tenant isolation."

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true", help="Fail on findings after printing counts.")

    def handle(self, *args, **options):
        report = foundation_counts()
        self.stdout.write(json.dumps(report, sort_keys=True, indent=2))
        if options["strict"] and any(report["findings"].values()):
            raise CommandError("Review ERP foundation findings before migration.")
