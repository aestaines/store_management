from unittest.mock import patch

from django.test import TestCase

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User, BusinessEntityStaffMembership
from apps.organization.models import JobPosition, PersonnelPositionAssignment, JobPositionPageAccess, PersonnelPageOverride
from .entitlements import ModuleStatus
from .models import RegisteredModule, RegisteredPage
from .page_authorization import resolve_page_access


@patch("apps.core.page_authorization.module_status", return_value=ModuleStatus(True, "ready"))
class PageAuthorizationTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.worker = User.objects.create_user(username="worker", email="worker@example.test")
        self.platform = User.objects.create_user(username="platform", email="platform@example.test", is_superuser=True)
        self.business = create_business_entity(owner=self.owner, code="ONE", registered_name="One")
        self.member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.business, user=self.worker, created_by=self.owner,
            employee_id="EMP001", lifecycle_status="active", is_active=True, restricted_login=True,
        )
        self.position = JobPosition.objects.create(business_entity=self.business, code="cashier", title="Cashier")
        PersonnelPositionAssignment.objects.create(membership=self.member, position=self.position)
        module = RegisteredModule.objects.create(key="aes.platform.dashboard", plugin="aes.platform",
                                                  definition={}, available=True, enabled=True)
        self.page = RegisteredPage.objects.create(key="dashboard.home", module=module, label="Dashboard", is_active=True)

    def resolve(self, actor, **kwargs):
        return resolve_page_access(**dict(actor=actor, business_id=self.business.pk, page_key=self.page.pk, **kwargs))

    def test_owner_and_platform(self, status):
        self.assertTrue(self.resolve(self.owner).granted)
        self.assertFalse(self.resolve(self.platform).granted)

    def test_suspension_and_inactive_page(self, status):
        status.return_value = ModuleStatus(False, "suspended")
        self.assertFalse(self.resolve(self.owner).granted)
        status.return_value = ModuleStatus(True, "ready")
        self.page.is_active = False
        self.page.save()
        self.assertFalse(self.resolve(self.owner).granted)

    def test_invalid_personnel_identity_denied(self, status):
        # No primary branch assignment: real membership validator must reject.
        self.assertFalse(self.resolve(self.worker).granted)

    def test_inheritance_and_overrides(self, status):
        # Isolate grant precedence from the existing identity validator.
        with patch("apps.core.page_authorization.validated_personnel_membership", return_value=self.member):
            self.assertFalse(self.resolve(self.worker).granted)
            grant = JobPositionPageAccess.objects.create(position=self.position, page=self.page, is_allowed=True)
            self.assertTrue(self.resolve(self.worker).granted)
            override = PersonnelPageOverride.objects.create(membership=self.member, page=self.page, decision="deny")
            self.assertFalse(self.resolve(self.worker).granted)
            grant.is_allowed = False
            grant.save()
            override.decision = "allow"
            override.save()
            self.assertTrue(self.resolve(self.worker).granted)
            override.delete()
            self.assertFalse(self.resolve(self.worker).granted)

    def test_invalid_branch_denied(self, status):
        self.assertFalse(self.resolve(self.owner, branch_id=999999).granted)

    def test_administrator_grant_and_revocation(self, status):
        from apps.accounts.business_access import add_business_administrator, deactivate_business_membership
        from .models import AdministratorPageGrant

        admin = User.objects.create_user(username="delegate", email="delegate@example.test")
        member = add_business_administrator(actor=self.owner, business_entity=self.business, user=admin)
        self.assertFalse(self.resolve(admin).granted)
        AdministratorPageGrant.objects.create(membership=member, page=self.page)
        self.assertTrue(self.resolve(admin).granted)
        self.assertFalse(self.resolve(admin, branch_id=999999).granted)
        status.return_value = ModuleStatus(False, "suspended")
        self.assertFalse(self.resolve(admin).granted)
        status.return_value = ModuleStatus(True, "ready")
        deactivate_business_membership(actor=self.owner, business_entity=self.business, user=admin)
        self.assertFalse(member.page_grants.exists())
        self.assertFalse(self.resolve(admin).granted)
        add_business_administrator(actor=self.owner, business_entity=self.business, user=admin)
        self.assertFalse(self.resolve(admin).granted)

    def test_real_personnel_branch_scope_and_revocation(self, status):
        from apps.accounts.models import UserStoreAssignment
        from apps.stores.models import Store

        primary = Store.objects.create(name="Main", code="MAIN", business_entity=self.business)
        secondary = Store.objects.create(name="Secondary", code="SECOND", business_entity=self.business)
        other = create_business_entity(owner=self.owner, code="TWO", registered_name="Two")
        foreign = Store.objects.create(name="Foreign", code="FOREIGN", business_entity=other)
        self.worker.store = primary
        self.worker.save(update_fields=["store"])
        assignment, _ = UserStoreAssignment.objects.update_or_create(
            user=self.worker, store=primary, defaults={"is_active": True})
        JobPositionPageAccess.objects.create(position=self.position, page=self.page, is_allowed=True)

        self.assertTrue(self.resolve(self.worker, branch_id=primary.pk).granted)
        self.assertFalse(self.resolve(self.worker, branch_id=secondary.pk).granted)
        self.assertFalse(self.resolve(self.worker, branch_id=foreign.pk).granted)
        self.assertFalse(resolve_page_access(actor=self.worker, business_id=other.pk,
                                            page_key=self.page.pk, branch_id=foreign.pk).granted)

        extra, _ = UserStoreAssignment.objects.update_or_create(
            user=self.worker, store=secondary, defaults={"is_active": True})
        self.assertTrue(self.resolve(self.worker, branch_id=secondary.pk).granted)
        extra.is_active = False
        extra.save(update_fields=["is_active"])
        self.assertFalse(self.resolve(self.worker, branch_id=secondary.pk).granted)
        self.assertTrue(self.resolve(self.worker, branch_id=primary.pk).granted)

        assignment.is_active = False
        assignment.save(update_fields=["is_active"])
        self.assertFalse(self.resolve(self.worker, branch_id=primary.pk).granted)
        self.assertFalse(self.resolve(self.worker).granted)
