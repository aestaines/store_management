from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import BusinessEntityMembership, UserStoreAssignment
from apps.core.models import BusinessSubscription
from apps.core.test_sidebar import FULL_WORKSPACE, full_workspace
from apps.stores.business_workspace_session import KEY
from apps.stores.models import Store
from .models import Customer, CustomerPortalProfile, CustomerConnectionSettings, CustomerRelationship

User = get_user_model()


@override_settings(**{**FULL_WORKSPACE, "ERP_CUSTOMER_PORTAL_ENABLED": True, "DEBUG": True, "APP_ENV": "test"})
@skipUnlessDBFeature("has_select_for_update")
class CustomerPortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.business, cls.branch, cls.plan = full_workspace()
        cls.other_owner = User.objects.create_user(username="second-owner", email="second@example.test")
        cls.other = create_business_entity(owner=cls.other_owner, code="OTHER", registered_name="Other wholesale")
        cls.other_branch = Store.objects.create(business_entity=cls.other, code="MAIN", name="Other branch")
        BusinessSubscription.objects.create(business=cls.other, plan=cls.plan, starts_at=timezone.now(), is_active=True)
        cls.buyer = User.objects.create_user(username="demo-buyer", email="buyer@example.test", password="Synthetic-customer!42")
        CustomerPortalProfile.objects.create(user=cls.buyer, portal_only=True)
        cls.second_buyer = User.objects.create_user(username="second-buyer", email="buyer2@example.test")
        CustomerPortalProfile.objects.create(user=cls.second_buyer, portal_only=True)
        cls.customer = Customer.objects.create(business_entity=cls.business, name="Existing buyer", loyalty_points=50)
        cls.foreign = Customer.objects.create(business_entity=cls.other, name="Secret foreign customer")
        cls.invitation = CustomerConnectionSettings.objects.create(business=cls.business, accepting=True)
        cls.other_invitation = CustomerConnectionSettings.objects.create(business=cls.other, accepting=True)

    def url(self, route, *args):
        return reverse("customer_portal:" + route, args=args)

    def enter_owner(self, owner=None, business=None, branch=None):
        self.client.force_login(owner or self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": (business or self.business).pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": (branch or self.branch).pk})
        return self.client.session[KEY]["revision"]

    def apply(self, buyer=None, invitation=None, **extra):
        self.client.force_login(buyer or self.buyer)
        return self.client.post(self.url("apply"), {
            "code": str((invitation or self.invitation).code), "name": "Ana's Store", **extra})

    def review(self, row, revision, **data):
        return self.client.post(self.url("decide", row.pk), {"workspace_revision": revision, **data})

    def test_end_to_end_existing_customer_and_separate_businesses(self):
        self.assertTrue(self.client.login(username="demo-buyer", password="Synthetic-customer!42"))
        self.assertEqual(self.client.get(self.url("home")).status_code, 200)
        for _ in range(2):
            self.assertRedirects(self.apply(), self.url("home"))
        self.assertEqual(CustomerRelationship.objects.count(), 1)
        row = CustomerRelationship.objects.get()
        self.assertEqual(row.status, "pending")
        self.assertIsNone(row.customer_id)
        self.assertContains(self.client.get(self.url("home")), "Pending approval")
        # The buyer cannot grant a relationship or inspect internal customer records.
        self.assertEqual(self.client.get(self.url("manage")).status_code, 403)
        self.assertEqual(self.client.get(reverse("customers:customer_detail", args=[self.customer.pk])).status_code, 403)
        self.assertEqual(self.client.post(self.url("decide", row.pk), {"decision": "link", "customer": self.customer.pk}).status_code, 403)
        revision = self.enter_owner()
        self.assertContains(self.client.get(reverse("customers:customer_list")), self.url("manage"))
        self.assertContains(self.client.get(self.url("detail", row.pk)), self.customer.name)
        self.assertNotContains(self.client.get(self.url("detail", row.pk)), self.foreign.name)
        self.assertEqual(self.review(row, "stale", decision="link", customer=self.customer.pk).status_code, 403)
        self.assertRedirects(self.review(row, revision, decision="link", customer=self.foreign.pk), self.url("detail", row.pk))
        row.refresh_from_db()
        self.assertEqual(row.status, "pending")
        self.assertRedirects(self.review(row, revision, decision="link", customer=self.customer.pk), self.url("detail", row.pk))
        row.refresh_from_db()
        self.assertEqual((row.status, row.customer_id, row.reviewed_by_id), ("approved", self.customer.pk, self.owner.pk))
        self.assertEqual(Customer.objects.count(), 2)
        self.assertContains(self.client.get(reverse("customers:customer_detail", args=[self.customer.pk])),
                            self.url("detail", row.pk))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.loyalty_points, 50)
        self.assertFalse(BusinessEntityMembership.objects.filter(user=self.buyer).exists())
        self.assertFalse(UserStoreAssignment.objects.filter(user=self.buyer).exists())
        self.assertFalse(self.buyer.groups.exists())
        # Same account may apply to a different business without gaining the first business's identity.
        self.assertRedirects(self.apply(invitation=self.other_invitation), self.url("home"))
        self.assertContains(self.client.get(self.url("home")), "Approved")
        self.assertContains(self.client.get(self.url("home")), "Other wholesale")
        second = CustomerRelationship.objects.get(business=self.other)
        self.assertEqual(second.status, "pending")
        self.enter_owner()
        self.assertEqual(self.client.get(self.url("detail", second.pk)).status_code, 404)
        self.assertNotContains(self.client.get(self.url("manage")), self.other.registered_name)
        other_revision = self.enter_owner(self.other_owner, self.other, self.other_branch)
        self.assertRedirects(self.review(second, other_revision, decision="create"), self.url("detail", second.pk))
        second.refresh_from_db()
        self.assertEqual(second.customer.business_entity_id, self.other.pk)
        self.assertNotEqual(second.customer_id, row.customer_id)

    def test_invitation_revocation_and_exclusive_link(self):
        self.apply()
        self.apply(buyer=self.second_buyer)
        rows = list(CustomerRelationship.objects.order_by("pk"))
        revision = self.enter_owner()
        self.review(rows[0], revision, decision="link", customer=self.customer.pk)
        self.review(rows[1], revision, decision="link", customer=self.customer.pk)
        rows[1].refresh_from_db()
        self.assertEqual(rows[1].status, "pending")
        self.review(rows[1], revision, decision="reject")
        rows[1].refresh_from_db()
        self.assertEqual(rows[1].status, "rejected")
        self.review(rows[0], revision, decision="suspend")
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(self.url("home")), "Suspended")
        revision = self.enter_owner()
        self.review(rows[0], revision, decision="resume")
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(self.url("home")), "Approved")
        revision = self.enter_owner()
        old_code = self.invitation.code
        self.client.post(self.url("settings"), {"workspace_revision": revision, "operation": "rotate"})
        self.invitation.refresh_from_db()
        self.assertNotEqual(self.invitation.code, old_code)
        self.apply(code=str(old_code), buyer=User.objects.create_user(username="third", email="third@example.test"))
        self.assertEqual(CustomerRelationship.objects.count(), 2)
        revision = self.enter_owner()
        self.client.post(self.url("settings"), {"workspace_revision": revision, "operation": "disable"})
        self.invitation.refresh_from_db()
        self.assertFalse(self.invitation.accepting)
        self.assertNotContains(self.client.get(self.url("manage")), str(self.invitation.code))

    def test_strict_owner_and_feature_boundary(self):
        self.client.force_login(self.buyer)
        for url in (reverse("sales:pos"), reverse("stores:business_workspace_choose"),
                    reverse("obligations:receivables"), reverse("core:communications"), self.url("manage")):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.get(self.url("apply")).status_code, 405)
        self.assertEqual(self.apply(status="approved").status_code, 403)
        self.assertEqual(CustomerRelationship.objects.count(), 0)
        with override_settings(ERP_CUSTOMER_PORTAL_ENABLED=False):
            self.assertEqual(self.client.get(self.url("home")).status_code, 403)
            self.assertEqual(self.client.get(reverse("customers:customer_list")).status_code, 403)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url("home")).status_code, 200)
        # A business owner may buy from another business, not approve a connection to own business.
        self.apply(buyer=self.owner)
        self.assertEqual(CustomerRelationship.objects.count(), 0)
        self.apply(buyer=self.owner, invitation=self.other_invitation)
        self.assertEqual(CustomerRelationship.objects.get().business_id, self.other.pk)
        self.assertFalse(CustomerPortalProfile.objects.get(user=self.owner).portal_only)
        self.enter_owner()
        self.assertEqual(self.client.get(reverse("customers:customer_list")).status_code, 200)

    def test_customer_availability_and_subscription_rechecked(self):
        self.apply()
        row = CustomerRelationship.objects.get()
        revision = self.enter_owner()
        self.review(row, revision, decision="link", customer=self.customer.pk)
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(self.url("home")), "Approved")
        Customer.objects.filter(pk=self.customer.pk).update(is_active=False)
        self.assertContains(self.client.get(self.url("home")), "Unavailable")
        Customer.objects.filter(pk=self.customer.pk).update(is_active=True)
        self.plan.modules.remove("aes.retail.customers")
        self.assertContains(self.client.get(self.url("home")), "Unavailable")
        self.enter_owner()
        self.assertEqual(self.client.get(self.url("manage")).status_code, 403)

    def test_provisioned_login_is_ordinary_password_authenticated_and_no_grants(self):
        with patch("apps.customers.management.commands.create_portal_customer.getpass",
                   side_effect=["Synthetic-portal!42", "Synthetic-portal!42"]):
            call_command("create_portal_customer", username="new-buyer", email="new@example.test",
                         name="New buyer", stdout=StringIO())
        user = User.objects.get(username="new-buyer")
        self.assertTrue(user.check_password("Synthetic-portal!42"))
        self.assertTrue(user.customer_portal_profile.portal_only)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertFalse(user.groups.exists() or user.user_permissions.exists())
        self.assertIsNone(user.store_id)
        response = self.client.post(reverse("accounts:login"), {
            "username": "new-buyer", "password": "Synthetic-portal!42"})
        self.assertRedirects(response, self.url("home"))
        with self.assertRaises(CommandError):
            call_command("create_portal_customer", username="new-buyer", email="new@example.test", stdout=StringIO())
        with override_settings(DEBUG=False):
            with self.assertRaises(CommandError):
                call_command("create_portal_customer", username="another", email="another@example.test", stdout=StringIO())

    @override_settings(OTP_LOGIN_INTEGRATION_ENABLED=True)
    def test_existing_secure_login_redirects_customer_only_without_staff_context(self):
        response = self.client.post(reverse("accounts:login"), {
            "username": "demo-buyer", "password": "Synthetic-customer!42"})
        self.assertRedirects(response, self.url("home"))
        self.assertEqual(self.client.get(reverse("customers:customer_list")).status_code, 403)

    def test_database_constraints_reject_unreviewed_link(self):
        self.apply()
        row = CustomerRelationship.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            CustomerRelationship.objects.filter(pk=row.pk).update(customer=self.customer)
