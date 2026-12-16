from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from apps.accounts.models import BusinessEntityStaffMembership, UserStoreAssignment
from apps.accounts.tenant_access import tenant_stores, tenant_primary_store
from apps.stores.models import BusinessEntity, Store


class Command(BaseCommand):
    help = "Report tenant authorization readiness without modifying database records."

    def handle(self, *args, **options):
        unclaimed = BusinessEntity.objects.filter(is_active=True, primary_owner__isnull=True).count()
        unregistered = Store.objects.filter(is_active=True, business_entity__isnull=True).count()
        missing_ids = BusinessEntityStaffMembership.objects.filter(employee_id__isnull=True).count()
        missing_ids += BusinessEntityStaffMembership.objects.filter(employee_id="").count()
        invalid_assignments = 0
        invalid_primary = 0
        for user in get_user_model().objects.filter(is_active=True):
            authorized = tenant_stores(user)
            invalid_assignments += UserStoreAssignment.objects.filter(
                user=user, is_active=True
            ).exclude(store_id__in=authorized.values("pk")).count()
            if user.store_id and tenant_primary_store(user) is None:
                invalid_primary += 1
        for label, count in (
            ("Active businesses without primary owner", unclaimed),
            ("Active branches without business", unregistered),
            ("Staff memberships without employee ID", missing_ids),
            ("Active assignments outside strict scope for active users", invalid_assignments),
            ("Active users with invalid configured primary branch", invalid_primary),
        ):
            self.stdout.write(f"{label}: {count}")
        self.stdout.write("Read-only diagnostic; zero findings do not certify full tenant isolation.")
