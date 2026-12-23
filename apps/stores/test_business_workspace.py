from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import (
    User, BusinessEntityMembership, BusinessEntityStaffMembership, UserStoreAssignment,
)
from .models import Store
from .business_workspace import businesses, branches


class BusinessWorkspaceTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="workspace-owner", email="workspace-owner@example.test")
        self.other = User.objects.create_user(username="workspace-other", email="workspace-other@example.test")
        self.admin = User.objects.create_user(username="workspace-admin", email="workspace-admin@example.test")
        self.worker = User.objects.create_user(username="workspace-worker", email="workspace-worker@example.test")
        self.a = create_business_entity(owner=self.owner, code="WA", registered_name="Workspace A")
        self.b = create_business_entity(owner=self.owner, code="WB", registered_name="Workspace B")
        self.foreign = create_business_entity(owner=self.other, code="WF", registered_name="Foreign")
        self.branch = Store.objects.create(name="Main", code="WA1", business_entity=self.a)
        self.foreign_branch = Store.objects.create(name="Main", code="WF1", business_entity=self.foreign)

    def test_owner_businesses_and_operational_branch_scope(self):
        self.assertEqual(list(businesses(self.owner)), [self.a, self.b])
        self.assertFalse(branches(self.owner, self.a.pk).exists())
        UserStoreAssignment.objects.update_or_create(user=self.owner, store=self.branch, defaults={"is_active": True})
        UserStoreAssignment.objects.update_or_create(user=self.owner, store=self.foreign_branch, defaults={"is_active": True})
        self.assertEqual(list(branches(self.owner, self.a.pk)), [self.branch])
        self.assertFalse(branches(self.owner, self.foreign.pk).exists())

    def test_administrator_revocation(self):
        member = BusinessEntityMembership.objects.create(
            user=self.admin, business_entity=self.a, role="administrator", is_active=True)
        self.assertEqual(list(businesses(self.admin)), [self.a])
        member.is_active = False
        member.save(update_fields=["is_active"])
        self.assertFalse(businesses(self.admin).exists())

    def test_personnel_existing_guard_is_preserved(self):
        self.worker.store = self.branch
        self.worker.save(update_fields=["store"])
        assignment, _ = UserStoreAssignment.objects.update_or_create(
            user=self.worker, store=self.branch, defaults={"is_active": True})
        BusinessEntityStaffMembership.objects.create(
            user=self.worker, business_entity=self.a, created_by=self.owner,
            employee_id="WS001", restricted_login=True, lifecycle_status="active", is_active=True)
        self.assertEqual(list(businesses(self.worker)), [self.a])
        self.assertEqual(list(branches(self.worker, self.a.pk)), [self.branch])
        self.assertFalse(branches(self.worker, self.foreign.pk).exists())
        assignment.is_active = False
        assignment.save(update_fields=["is_active"])
        self.assertFalse(businesses(self.worker).exists())

    def test_inactive_business_and_stale_user(self):
        self.a.is_active = False
        self.a.save(update_fields=["is_active"])
        self.assertEqual(list(businesses(self.owner)), [self.b])
        User.objects.filter(pk=self.owner.pk).update(is_active=False)
        self.assertFalse(businesses(self.owner).exists())

    def test_platform_anonymous_and_unassigned(self):
        platform = User.objects.create_superuser(username="workspace-platform", email="workspace-platform@example.test", password="test-password")
        for actor in (platform, AnonymousUser(), self.admin):
            self.assertFalse(businesses(actor).exists())
            self.assertFalse(branches(actor, self.a.pk).exists())
