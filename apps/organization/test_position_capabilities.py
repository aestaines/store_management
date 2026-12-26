from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from apps.accounts.business_access import create_business_entity, add_business_administrator
from apps.accounts.models import User
from apps.core.entitlements import ModuleStatus
from apps.core.models import RegisteredModule, ModuleResource, CapabilityAction, ResourceCapability
from .models import JobPosition, JobPositionCapability
from .capability_assignments import replace_position_capabilities


class PositionCapabilityTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.other = User.objects.create_user(username="other", email="other@example.test")
        self.admin = User.objects.create_user(username="admin", email="admin@example.test")
        self.platform = User.objects.create_user(username="platform", email="platform@example.test", is_superuser=True)
        self.business = create_business_entity(owner=self.owner, code="ONE", registered_name="One")
        self.second = create_business_entity(owner=self.other, code="TWO", registered_name="Two")
        add_business_administrator(actor=self.owner, business_entity=self.business, user=self.admin)
        self.position = JobPosition.objects.create(business_entity=self.business, code="cashier", title="Cashier")
        self.foreign = JobPosition.objects.create(business_entity=self.second, code="cashier", title="Cashier")
        module = RegisteredModule.objects.create(key="test.retail.catalog", plugin="test.retail", definition={}, available=True, enabled=True)
        resource = ModuleResource.objects.create(module=module, code="products", name="Products")
        self.cap = ResourceCapability.objects.create(resource=resource, action=CapabilityAction.objects.create(code="view", name="View"))
        self.edit = ResourceCapability.objects.create(resource=resource, action=CapabilityAction.objects.create(code="update", name="Update"))

    def replace(self, actor, ids, position=None):
        return replace_position_capabilities(actor=actor, business_id=self.business.pk,
                                             position_id=(position or self.position).pk, capability_ids=ids)

    @patch("apps.organization.capability_assignments.subscription_snapshot")
    @patch("apps.organization.capability_assignments.module_status", return_value=ModuleStatus(True, "ready"))
    def test_owner_replaces_and_admin_is_denied(self, status, snapshot):
        self.replace(self.owner, [self.cap.pk, self.edit.pk])
        with self.assertRaises(PermissionDenied):
            self.replace(self.admin, [self.cap.pk])
        self.assertEqual(
            set(self.position.capability_grants.filter(
                is_active=True
            ).values_list("capability_id", flat=True)),
            {self.cap.pk, self.edit.pk},
        )
        self.replace(self.owner, [self.cap.pk])
        self.assertEqual(list(self.position.capability_grants.filter(is_active=True).values_list("capability_id", flat=True)), [self.cap.pk])
        self.replace(self.owner, [])
        self.assertFalse(self.position.capability_grants.filter(is_active=True).exists())
        self.assertEqual(self.position.capability_grants.count(), 2)
        self.position.refresh_from_db()
        self.assertEqual(self.position.access_policy, {})

    def test_foreign_owner_platform_and_foreign_position_denied(self):
        for actor in (self.other, self.platform):
            with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                self.replace(actor, [self.cap.pk])
        with self.assertRaises(ValidationError):
            self.replace(self.owner, [self.cap.pk], self.foreign)
        self.assertFalse(JobPositionCapability.objects.exists())

    @patch("apps.organization.capability_assignments.subscription_snapshot")
    @patch("apps.organization.capability_assignments.module_status", return_value=ModuleStatus(False, "outside_plan"))
    def test_unentitled_replacement_preserves_previous_grant(self, status, snapshot):
        JobPositionCapability.objects.create(position=self.position, capability=self.cap)
        with self.assertRaises(PermissionDenied):
            self.replace(self.owner, [self.edit.pk])
        self.assertTrue(self.position.capability_grants.get().is_active)

    def test_duplicate_identity_and_protection(self):
        grant = JobPositionCapability.objects.create(position=self.position, capability=self.cap)
        with self.assertRaises(ValidationError):
            JobPositionCapability.objects.create(position=self.position, capability=self.cap)
        with self.assertRaises(IntegrityError), transaction.atomic():
            JobPositionCapability.objects.bulk_create([JobPositionCapability(position=self.position, capability=self.cap)])
        grant.capability = self.edit
        with self.assertRaises(ValidationError):
            grant.save()
        for obj in (self.position, self.cap):
            with self.assertRaises(ProtectedError):
                obj.delete()

    def test_inactive_capability_cannot_be_granted(self):
        self.cap.is_active = False
        self.cap.save()
        with self.assertRaises(ValidationError):
            JobPositionCapability.objects.create(position=self.position, capability=self.cap)
        self.assertFalse(JobPositionCapability.objects.exists())


    @patch("apps.organization.capability_matrix.subscription_snapshot")
    @patch("apps.organization.capability_matrix.module_status", return_value=ModuleStatus(True, "ready"))
    def test_matrix_save_preserves_hidden_grants_and_rejects_stale_edits(self, status, snapshot):
        from .capability_assignments import save_capability_matrix
        JobPositionCapability.objects.create(position=self.position, capability=self.edit)
        self.edit.is_active = False
        self.edit.save()
        args = dict(actor=self.owner, business_id=self.business.pk, position_id=self.position.pk,
                    capability_ids=[self.cap.pk], expected_selected=[], expected_editable=[self.cap.pk])
        save_capability_matrix(**args)
        self.assertEqual(set(self.position.capability_grants.filter(is_active=True).values_list("capability_id", flat=True)),
                         {self.cap.pk, self.edit.pk})
        with self.assertRaises(ValidationError):
            save_capability_matrix(**args)
        with self.assertRaises(PermissionDenied):
            save_capability_matrix(**{**args, "capability_ids": [self.edit.pk]})
        save_capability_matrix(**{**args, "capability_ids": [], "expected_selected": [self.cap.pk]})
        self.assertEqual(list(self.position.capability_grants.filter(is_active=True).values_list("capability_id", flat=True)),
                         [self.edit.pk])

    def test_matrix_save_denies_nonowners_and_foreign_positions(self):
        from .capability_assignments import save_capability_matrix
        args = dict(business_id=self.business.pk, position_id=self.position.pk,
                    capability_ids=[], expected_selected=[], expected_editable=[])
        for actor in (self.other, self.admin, self.platform):
            with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                save_capability_matrix(actor=actor, **args)
        with self.assertRaises(ValidationError):
            save_capability_matrix(actor=self.owner, **{**args, "position_id": self.foreign.pk})

    @patch("apps.organization.capability_matrix.subscription_snapshot")
    @patch("apps.organization.capability_matrix.module_status", return_value=ModuleStatus(False, "outside_plan"))
    def test_matrix_excludes_unentitled_module(self, status, snapshot):
        from .capability_matrix import build_capability_matrix
        self.assertEqual(build_capability_matrix(business_id=self.business.pk, position_id=self.position.pk), [])

    @patch("apps.organization.capability_matrix.subscription_snapshot")
    @patch("apps.organization.capability_matrix.module_status", return_value=ModuleStatus(True, "ready"))
    def test_editor_review_and_save(self, status, snapshot):
        from django.urls import reverse
        url = reverse("organization:position_capabilities", args=[self.business.pk, self.position.pk])
        self.client.force_login(self.owner)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Products")
        revision = response.context["revision"]
        response = self.client.post(url, {"revision": "invalid", "confirm": "yes", "capabilities": [self.cap.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.position.capability_grants.exists())
        response = self.client.post(url, {"revision": revision, "confirm": "yes", "capabilities": [self.cap.pk]})
        self.assertRedirects(response, url, fetch_redirect_response=False)
        self.assertTrue(self.position.capability_grants.filter(capability=self.cap, is_active=True).exists())
        response = self.client.post(url, {"revision": revision, "confirm": "yes", "capabilities": []})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.position.capability_grants.filter(capability=self.cap, is_active=True).exists())
