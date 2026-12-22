from django.core.management.base import BaseCommand
from django.db.models import Q
from apps.accounts.models import BusinessEntityMembership, BusinessEntityStaffMembership, UserStoreAssignment


class Command(BaseCommand):
    help = "Report personnel authorization inconsistencies without changing records."

    def add_arguments(self, parser):
        parser.add_argument("--user-id", type=int)
        parser.add_argument("--business-id", type=int)

    def handle(self, *args, **options):
        members = BusinessEntityStaffMembership.objects.select_related("user", "business_entity").filter(
            Q(restricted_login=True) | Q(lifecycle_status="pending")
        )
        if options.get("user_id") is not None:
            members = members.filter(user_id=options["user_id"])
        if options.get("business_id") is not None:
            members = members.filter(business_entity_id=options["business_id"])
        findings = 0
        for member in members.iterator():
            user = member.user
            issues = []
            admin = BusinessEntityMembership.objects.filter(user=user)
            if admin.filter(is_active=False, permission_grants__isnull=False).exists():
                issues.append("inactive administrator retains delegated grants")
            if member.lifecycle_status == "active" and member.is_active:
                if not user.is_active:
                    issues.append("active personnel has disabled login")
                if admin.filter(is_active=True).exists():
                    issues.append("conflicting active administrator membership")
                if user.is_staff or user.is_superuser or user.groups.exists() or user.user_permissions.exists():
                    issues.append("conflicting global authority")
                assignments = UserStoreAssignment.objects.filter(user=user, is_active=True)
                eligible = assignments.filter(store__business_entity_id=member.business_entity_id, store__is_active=True)
                if not eligible.filter(store_id=user.store_id).exists():
                    issues.append("missing valid primary branch assignment")
                if assignments.exclude(pk__in=eligible.values("pk")).exists():
                    issues.append("out-of-scope or inactive branch assignment")
                if not member.business_entity.is_active:
                    issues.append("inactive business")
            from apps.core.models import CashierApproval
            from apps.accounts.operational_access import scope_for
            from apps.accounts.branch_permissions import appointment_for
            approval = CashierApproval.objects.filter(member=member).first()
            if approval and "scope" in approval.snapshot:
                scope = scope_for(member, appointment_for(member))
                if not scope or approval.snapshot["scope"] != scope:
                    issues.append("stale assignment-bound individual approval")
            if member.lifecycle_status == "inactive" and user.is_active:
                issues.append("inactive personnel has enabled account; review other account roles")
            if issues:
                findings += len(issues)
                self.stdout.write(f"User {user.pk}, business {member.business_entity_id}: " + "; ".join(issues))
        self.stdout.write(f"Findings: {findings}. No records changed.")
