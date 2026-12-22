from unittest.mock import patch

from django.test import TestCase
from django.contrib.auth.models import AnonymousUser

from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.accounts.models import User, BusinessEntityStaffMembership
from apps.organization.models import JobPosition, PersonnelPositionAssignment, JobPositionCapability
from .models import RegisteredModule, ModuleResource, CapabilityAction, ResourceCapability
from .entitlements import ModuleStatus
from .effective_permissions import resolve_personnel_grant, resolve_personnel_permission, resolve_tenant_administration


class EffectivePermissionTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.staff = User.objects.create_user(username="staff", email="staff@example.test")
        self.platform = User.objects.create_user(username="platform", email="platform@example.test", is_superuser=True)
        self.business = create_business_entity(owner=self.owner, code="ONE", registered_name="One")
        self.other = create_business_entity(owner=self.staff, code="TWO", registered_name="Two")
        self.member = BusinessEntityStaffMembership.objects.create(business_entity=self.business, user=self.staff, created_by=self.owner)
        self.position = JobPosition.objects.create(business_entity=self.business, code="cashier", title="Cashier")
        self.assignment = PersonnelPositionAssignment.objects.create(membership=self.member, position=self.position)
        self.module = RegisteredModule.objects.create(key="test.retail.catalog", plugin="test.retail", definition={}, available=True, enabled=True)
        resource = ModuleResource.objects.create(module=self.module, code="products", name="Products")
        capability = ResourceCapability.objects.create(resource=resource, action=CapabilityAction.objects.create(code="view", name="View"))
        self.grant = JobPositionCapability.objects.create(position=self.position, capability=capability)

    def lookup(self, actor=None, **kwargs):
        params = dict(actor=self.staff if actor is None else actor, business_id=self.business.pk,
                      module_key=self.module.pk, resource_code="products", action_code="view")
        params.update(kwargs)
        return resolve_personnel_grant(**params)

    def permission(self, **kwargs):
        params = dict(actor=self.staff, business_id=self.business.pk, module_key=self.module.pk,
                      resource_code="products", action_code="view")
        params.update(kwargs)
        return resolve_personnel_permission(**params)

    def test_explicit_grant_and_no_fallback(self):
        self.assertTrue(self.lookup().granted)
        self.assertFalse(self.lookup(action_code="delete").granted)
        self.assertFalse(self.lookup(business_id=self.other.pk).granted)
        self.assertFalse(self.lookup(actor=self.owner).granted)
        self.assertFalse(self.lookup(actor=self.platform).granted)
        self.assertFalse(self.lookup(actor=AnonymousUser()).granted)

    def test_revocation_and_lifecycle(self):
        self.grant.is_active = False
        self.grant.save()
        self.assertFalse(self.lookup().granted)
        self.grant.is_active = True
        self.grant.save()
        self.member.lifecycle_status = "pending"
        self.member.save(update_fields=["lifecycle_status"])
        self.assertFalse(self.lookup().granted)

    def test_missing_subscription_denied(self):
        self.assertFalse(self.permission().granted)

    @patch("apps.core.entitlements.module_status", return_value=ModuleStatus(True, "ready"))
    def test_branch_not_assigned(self, status):
        self.assertTrue(self.permission().granted)
        self.assertEqual(self.permission(branch_id=999999).reason, "branch_not_assigned")

    @patch("apps.core.entitlements.module_status", return_value=ModuleStatus(True, "setup", ("branch",)))
    def test_incomplete_setup_denied(self, status):
        self.assertEqual(self.permission().reason, "setup_incomplete")

    def test_administration_is_tenant_scoped(self):
        def admin(actor, business):
            return resolve_tenant_administration(actor=actor, business_id=business.pk)
        self.assertEqual(admin(self.owner, self.business).reason, "owner")
        self.assertFalse(admin(self.owner, self.other).granted)
        self.assertFalse(admin(self.platform, self.business).granted)
        self.assertFalse(admin(self.staff, self.business).granted)
        membership = add_business_administrator(actor=self.owner, business_entity=self.business, user=self.staff)
        self.assertEqual(admin(self.staff, self.business).reason, "administrator")
        membership.is_active = False
        membership.save(update_fields=["is_active"])
        self.assertFalse(admin(self.staff, self.business).granted)

    def test_restricted_personnel_explicit_grant_requires_valid_scope(self):
        from apps.accounts.models import BusinessEntityMembership, UserStoreAssignment
        from apps.stores.models import Store
        BusinessEntityMembership.objects.filter(user=self.staff, business_entity=self.other).update(is_active=False)
        self.member.restricted_login = True
        self.member.lifecycle_status = "active"
        self.member.is_active = True
        self.member.save(update_fields=["restricted_login", "lifecycle_status", "is_active"])
        branch = Store.objects.create(name="Main", code="MAIN", business_entity=self.business)
        self.staff.store = branch
        self.staff.save(update_fields=["store"])
        assignment = UserStoreAssignment.objects.create(user=self.staff, store=branch, is_active=True)
        self.assertTrue(self.lookup().granted)
        self.assertFalse(self.lookup(action_code="delete").granted)
        self.assertFalse(self.lookup(business_id=self.other.pk).granted)
        assignment.is_active = False
        assignment.save(update_fields=["is_active"])
        self.assertFalse(self.lookup().granted)

    def test_operational_resource_read_mapping(self):
        from apps.accounts.operational_access import resource_read_codes
        self.assertEqual(resource_read_codes(self.member, self.assignment), set())
        module = RegisteredModule.objects.create(
            key="aes.retail.catalog", plugin="aes.retail", definition={}, available=True, enabled=True,
        )
        resource = ModuleResource.objects.create(module=module, code="products", name="Products")
        capability = ResourceCapability.objects.create(resource=resource, action=self.grant.capability.action)
        grant = JobPositionCapability.objects.create(position=self.position, capability=capability)
        self.assertEqual(resource_read_codes(self.member, self.assignment), {"view_products"})
        self.assertEqual(resource_read_codes(self.member, self.assignment, configured=True), {"view_products"})
        grant.is_active = False
        grant.save()
        self.assertEqual(resource_read_codes(self.member, self.assignment), set())
        self.assertEqual(resource_read_codes(self.member, self.assignment, configured=True), {"view_products"})
        legacy = {"view_products", "view_sales"}
        effective = (legacy - resource_read_codes(self.member, self.assignment, configured=True)) | resource_read_codes(self.member, self.assignment)
        self.assertEqual(effective, {"view_sales"})
