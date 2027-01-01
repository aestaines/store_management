from django.test import TestCase
from django.urls import reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User, BusinessEntityStaffMembership, UserStoreAssignment
from apps.stores.models import Store, Warehouse, POSTerminal, RegistrationDocument
from apps.stores.selectors import get_active_store
from .test_stores import STORE_DATA


class SetupScopeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(username="first", email="first@example.com")
        other = User.objects.create_user(username="second", email="second@example.com")
        cls.a = create_business_entity(owner=cls.owner, code="A", registered_name="Alpha Retail")
        cls.b = create_business_entity(owner=other, code="B", registered_name="Beta Retail")
        cls.c = create_business_entity(owner=cls.owner, code="C", registered_name="Gamma Retail")
        cls.foreign = Store.objects.create(business_entity=cls.b, code="B1", name="Beta Shop", is_default=True)
        cls.branch = Store.objects.create(business_entity=cls.a, code="A1", name="Alpha Shop", is_default=True)
        cls.third = Store.objects.create(business_entity=cls.c, code="C1", name="Gamma Shop")
        cls.warehouse = Warehouse.objects.create(store=cls.foreign, code="W1", name="Beta Stock")
        cls.terminal = POSTerminal.objects.create(store=cls.foreign, code="T1", name="Beta Till")
        cls.document = RegistrationDocument.objects.create(store=cls.foreign, file="private.pdf")

    def setUp(self):
        self.client.force_login(self.owner)

    def test_printer_scope(self):
        from apps.stores.models import Printer
        profile = Printer.objects.create(name="Beta USB", store=self.foreign, terminal=self.terminal)
        self.assertNotContains(self.client.get(reverse("stores:settings") + "?tab=printers"), "Beta USB")
        self.assertEqual(self.client.get(reverse("stores:printer_edit", args=[profile.pk])).status_code, 404)
        url = reverse("stores:printer_create")
        self.assertNotContains(self.client.get(url), "Beta Till")
        data = dict(name="Counter", store=self.branch.pk, business_entity=self.a.pk,
                    connection="usb", purpose="receipt", receipt_format="roll57", is_active="on")
        self.client.post(url, dict(data, terminal=self.terminal.pk))
        self.assertEqual(Printer.objects.count(), 1)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertTrue(Printer.objects.filter(store=self.branch, name="Counter").exists())

    def test_settings_and_document_boundaries(self):
        response = self.client.get(reverse("stores:settings"))
        for label in ("Alpha Retail", "Gamma Retail", "Alpha Shop", "Gamma Shop"):
            self.assertContains(response, label)
        for label in ("Beta Retail", "Beta Shop", "Beta Stock", "Beta Till"):
            self.assertNotContains(response, label)
        self.assertIsNone(get_active_store(self.owner))
        self.foreign.refresh_from_db()
        self.assertTrue(self.foreign.is_default)
        for route, obj in (("business_entity_edit", self.b), ("store_edit", self.foreign),
                           ("warehouse_edit", self.warehouse), ("pos_terminal_edit", self.terminal),
                           ("registration_document_view", self.document)):
            url = reverse("stores:" + route, args=[obj.pk])
            self.assertEqual(self.client.get(url).status_code, 404)
        for route, obj in (("warehouse_toggle", self.warehouse), ("store_verify", self.foreign),
                           ("business_entity_verify", self.b)):
            self.assertEqual(self.client.post(reverse("stores:" + route, args=[obj.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("stores:business_entity_create")).status_code, 403)

    def test_setup_parent_ids_are_validated(self):
        for route in ("warehouse_create", "pos_terminal_create"):
            response = self.client.post(reverse("stores:" + route), {"store": self.foreign.pk})
            self.assertIn("store", response.context["form"].errors)
        create = reverse("stores:store_create")
        response = self.client.post(create, dict(STORE_DATA, business_entity=self.b.pk))
        self.assertIn("business_entity", response.context["form"].errors)
        self.assertEqual(self.client.post(create, dict(STORE_DATA, business_entity=self.a.pk)).status_code, 302)
        edit = reverse("stores:store_edit", args=[self.branch.pk])
        response = self.client.post(edit, dict(STORE_DATA, business_entity=self.c.pk))
        self.assertIn("business_entity", response.context["form"].errors)
        self.branch.refresh_from_db()
        self.assertEqual(self.branch.business_entity, self.a)

    def test_pending_account_and_primary_branch_are_bound_to_selected_business(self):
        suffix = f"?business={self.a.pk}"
        listing = reverse("accounts:personnel_list") + suffix
        page = self.client.get(listing)
        for name in ("personnel_import", "personnel_bulk_invitations", "personnel_create"):
            url = reverse("accounts:" + name)
            self.assertContains(page, url + suffix)
            self.assertEqual(self.client.get(url, {"business": self.b.pk}).status_code, 403)
            if name != "personnel_create":
                self.assertEqual([e.pk for e in self.client.get(url + suffix).context["entities"]], [self.a.pk])
        url = reverse("accounts:personnel_create") + suffix
        page = self.client.get(url)
        self.assertContains(page, "Alpha Shop")
        self.assertNotContains(page, "Gamma Shop")
        self.assertNotContains(page, "Beta Shop")
        data = dict(username="employee", email="employee@example.com", employee_id="E1", role="Cashier")
        for entity, branch in ((self.a, self.foreign), (self.a, self.third), (self.c, self.third)):
            self.client.post(url, dict(data, business_entity=entity.pk, primary_branch=branch.pk))
            self.assertFalse(User.objects.filter(username="employee").exists())
        result = self.client.post(url, dict(data, business_entity=self.a.pk, primary_branch=self.branch.pk))
        self.assertRedirects(result, listing)
        member = BusinessEntityStaffMembership.objects.get(business_entity=self.a, employee_id="E1")
        self.assertFalse(member.user.is_active)
        self.assertEqual(member.user.store_id, self.branch.pk)
        self.assertTrue(UserStoreAssignment.objects.filter(user=member.user, store=self.branch, is_active=True).exists())

    def test_regulatory_selectors_and_service_reject_foreign_business(self):
        from django.contrib.auth.models import Permission
        from django.core.exceptions import PermissionDenied
        from apps.stores.regulatory_services import create_regulatory_approval

        self.owner.user_permissions.add(Permission.objects.get(codename="manage_regulatory_approvals"))
        response = self.client.get(reverse("stores:regulatory_approval_create"))
        self.assertContains(response, "Alpha Retail")
        self.assertNotContains(response, "Beta Retail")
        url = reverse("stores:api_regulatory_approval_terminal_options")
        self.assertEqual(self.client.get(url, {"store_id": self.foreign.pk}).json(), {"results": []})
        with self.assertRaises(PermissionDenied):
            create_regulatory_approval(user=self.owner, data={"business_entity": self.b})

    def test_revocation_blocks_setup_and_operational_default(self):
        from apps.accounts.models import BusinessEntityMembership
        self.owner.store = self.branch
        self.owner.save(update_fields=["store"])
        UserStoreAssignment.objects.create(user=self.owner, store=self.branch)
        self.assertEqual(get_active_store(self.owner), self.branch)
        BusinessEntityMembership.objects.filter(user=self.owner, business_entity=self.a).update(is_active=False)
        self.assertIsNone(get_active_store(self.owner))
        self.assertEqual(self.client.get(reverse("stores:store_edit", args=[self.branch.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("accounts:personnel_create"), {"business": self.a.pk}).status_code, 403)
        self.assertEqual(self.client.get(reverse("stores:store_edit", args=[self.third.pk])).status_code, 200)

    def test_settings_filters_and_paging_are_scoped_to_the_submitted_tab(self):
        for i in range(11):
            Store.objects.create(business_entity=self.a, code=f"SHOP{i}", name=f"Outlet {i:02d}")
        response = self.client.get(reverse("stores:settings"), {
            "tab": "branches", "q": "Outlet", "status": "active", "page": 2,
        })
        self.assertContains(response, 'aria-label="Breadcrumb"')
        self.assertContains(response, "org-banner workspace-banner", count=1)
        self.assertContains(response, "Outlet 10")
        self.assertNotContains(response, "Outlet 00")
        self.assertNotContains(response, "Beta Shop")
        listings = response.context["listings"]
        self.assertEqual(listings["branches"]["page_obj"].paginator.count, 11)
        self.assertEqual(listings["branches"]["total"], 13)
        self.assertIn("tab=branches", listings["branches"]["querystring"])
        self.assertIn("q=Outlet", listings["branches"]["querystring"])
        self.assertEqual(listings["business"]["querystring"], "tab=business")
        self.assertEqual(len(listings["business"]["page_obj"]), 2)

    def test_search_never_expands_business_scope(self):
        for tab in ("business", "branches", "warehouses", "terminals"):
            response = self.client.get(reverse("stores:settings"), {"tab": tab, "q": "Beta"})
            self.assertEqual(response.context["listings"][tab]["page_obj"].paginator.count, 0)
        response = self.client.get(reverse("stores:business_administrator_index"), {"q": "Beta"})
        self.assertEqual(response.context["page_obj"].paginator.count, 0)
        response = self.client.get(reverse("stores:business_administrators", args=[self.a.pk]),
                                   {"q": "first", "status": "active"})
        self.assertEqual(response.context["page_obj"].paginator.count, 1)
