from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from apps.accounts.business_access import add_business_administrator, create_business_entity, transfer_business_ownership
from apps.accounts.models import User
from .administrator_page_access import replace_administrator_pages
from .models import RegisteredModule, RegisteredPage


@patch("apps.core.administrator_page_access.editable_pages", return_value={"dashboard.home", "catalog.products"})
class AdministratorPageAssignmentTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.admin = User.objects.create_user(username="delegate", email="delegate@example.test")
        self.other = User.objects.create_user(username="other", email="other@example.test")
        self.business = create_business_entity(owner=self.owner, code="ONE", registered_name="One")
        self.foreign = create_business_entity(owner=self.other, code="TWO", registered_name="Two")
        self.member = add_business_administrator(actor=self.owner, business_entity=self.business, user=self.admin)
        self.foreign_member = add_business_administrator(actor=self.other, business_entity=self.foreign, user=self.admin)
        module = RegisteredModule.objects.create(key="aes.platform.dashboard", plugin="aes.platform", definition={})
        RegisteredPage.objects.create(key="dashboard.home", module=module, label="Dashboard", is_active=True)

    def save_pages(self, **kwargs):
        params = dict(actor=self.owner, business_id=self.business.pk, membership_id=self.member.pk,
                      page_keys={"dashboard.home"}, expected_selected=set(), expected_editable={"dashboard.home"})
        params.update(kwargs)
        return replace_administrator_pages(**params)

    def test_grant_revoke_and_stale_edit(self, editable):
        self.save_pages()
        self.assertEqual(set(self.member.page_grants.values_list("page_id", flat=True)), {"dashboard.home"})
        with self.assertRaises(ValidationError):
            self.save_pages(page_keys=set())
        self.save_pages(page_keys=set(), expected_selected={"dashboard.home"})
        self.assertFalse(self.member.page_grants.exists())

    def test_unauthorized_actor_and_foreign_membership(self, editable):
        for actor in (self.admin, self.other):
            with self.assertRaises(PermissionDenied):
                self.save_pages(actor=actor)
        with self.assertRaises(PermissionDenied):
            self.save_pages(membership_id=self.foreign_member.pk)
        self.assertFalse(self.member.page_grants.exists())
        self.assertFalse(self.foreign_member.page_grants.exists())

    def test_nondelegable_and_unavailable_pages(self, editable):
        with self.assertRaises(PermissionDenied):
            self.save_pages(page_keys={"catalog.products"})
        editable.return_value = set()
        with self.assertRaises(PermissionDenied):
            self.save_pages()

    def test_ownership_transfer_clears_grants(self, editable):
        self.save_pages()
        transfer_business_ownership(actor=self.owner, business_entity=self.business, new_owner=self.admin)
        self.assertFalse(self.member.page_grants.exists())
