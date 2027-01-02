import uuid
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import BusinessEntityStaffMembership, User
from apps.accounts.personnel_invitations import issue_personnel_invitation
from apps.accounts.staff_branch_access import assign_staff_branch
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.staff_permissions import ELIGIBLE_CODES
from apps.catalog.models import Category, Product, ProductVariant, UnitOfMeasurement
from apps.core.models import BusinessSubscription, CashierApproval
from apps.core.registry import PLUGINS, synchronize, validate
from apps.inventory.models import StockLevel
from apps.organization.models import JobPosition, PersonnelPositionAssignment
from apps.sales.models import Sale
from apps.stores.models import POSTerminal, Store, Warehouse


class CashierAccessTests(TestCase):
    def setUp(self):
        synchronize(dry_run=False)
        self.owner = User.objects.create_user("owner", "owner@example.test")
        self.biz = create_business_entity(owner=self.owner, code="A", registered_name="Market")
        self.branch = Store.objects.create(business_entity=self.biz, name="Main", code="MAIN")
        self.floor = Warehouse.objects.create(store=self.branch, name="Floor", code="FL", is_default=True)
        self.terminal = POSTerminal.objects.create(store=self.branch, name="Counter", code="T1")
        call_command("provision_subscription", business=self.biz.pk, plan="retail", revision=1,
                     module=["aes.platform.dashboard", "aes.retail.catalog", "aes.retail.sales",
                             "aes.retail.inventory", "aes.retail.pos"], apply=True, stdout=StringIO())
        self.member = provision_staff_account(actor=self.owner, business_entity=self.biz, username="cashier",
            email="worker@example.test", role=BusinessEntityStaffMembership.PERSONNEL, employee_id="E1")
        assign_staff_branch(actor=self.owner, business_entity=self.biz, user=self.member.user,
                            store=self.branch, make_primary=True)
        position = JobPosition.objects.create(business_entity=self.biz, code="CS", title="Cashier")
        self.appointment = PersonnelPositionAssignment.objects.create(membership=self.member, position=position)
        with patch("apps.accounts.personnel_invitations.send_mail", return_value=True) as send:
            issue_personnel_invitation(actor=self.owner, membership=self.member)
        code = send.call_args.args[1].split("code is: ")[1].splitlines()[0]
        self.password = "Example-login-19028!"
        result = self.client.post(reverse("accounts:accept_personnel"),
                                  dict(code=code, password=self.password, confirmation=self.password))
        self.assertEqual(result.status_code, 302)
        self.member.refresh_from_db()
        self.user = self.member.user
        self.editor = reverse("accounts:personnel_permissions", args=[self.member.pk])
        self.client.force_login(self.owner)
        self.save_choices()

    def save_choices(self, discount="allow"):
        data = dict.fromkeys(ELIGIBLE_CODES, "inherit")
        data.update(action="save", version=self.client.get(self.editor).context["version"],
                    view_dashboard="allow", use_pos="allow", apply_discounts=discount)
        self.assertRedirects(self.client.post(self.editor, data), self.editor)

    def api(self, name, data):
        return self.client.post(reverse("sales:api_" + name), data, content_type="application/json")

    def test_activation_review_login_and_live_revocation(self):
        self.client.logout()
        result = self.client.post(reverse("accounts:login"), dict(username="cashier", password=self.password))
        self.assertRedirects(result, reverse("dashboard:index"))
        home = self.client.get(reverse("dashboard:index"))
        self.assertContains(home, "Open POS")
        self.assertContains(home, "POS Terminal")
        self.assertTrue(self.client.get(reverse("sales:pos")).context["config"]["canDiscount"])
        self.assertFalse(self.user.groups.exists())
        self.assertEqual(self.client.get(reverse("sales:sale_list")).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(self.editor, dict(action="reset", version=self.client.get(self.editor).context["version"]))
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("sales:pos")).status_code, 403)
        self.assertEqual(self.api("checkout", {}).status_code, 403)

    def test_walk_in_checkout_stock_scope_and_own_receipt(self):
        product = Product.objects.create(business_entity=self.biz, name="Tea", category=Category.objects.create(name="Drinks", code="DR"),
            base_unit=UnitOfMeasurement.objects.create(name="Piece", abbreviation="pc"))
        tea = ProductVariant.objects.create(product=product, sku="TEA1", selling_price=10)
        other = ProductVariant.objects.create(product=product, sku="TEA2", name="Other", selling_price=10)
        StockLevel.objects.create(variant=tea, warehouse=self.floor, quantity=5)
        foreign_business = create_business_entity(owner=self.owner, code="B", registered_name="Other Market")
        foreign_product = Product.objects.create(business_entity=foreign_business, name="Tea foreign",
            category=product.category, base_unit=product.base_unit)
        foreign = ProductVariant.objects.create(product=foreign_product, sku="TEA3", selling_price=10)
        StockLevel.objects.create(variant=foreign, warehouse=self.floor, quantity=5)
        self.client.force_login(self.user)
        self.assertEqual(self.api("terminal_acquire", {"terminal_id": self.terminal.pk}).status_code, 200)
        matches = self.client.get(reverse("sales:api_search"), {"q": "TEA"}).json()["results"]
        self.assertEqual([row["sku"] for row in matches], ["TEA1"])
        self.assertEqual(self.client.get(reverse("sales:api_lookup"), {"code": "TEA2"}).status_code, 404)
        self.assertEqual(self.client.get(reverse("sales:api_lookup"), {"code": "TEA3"}).status_code, 404)
        data = dict(key=str(uuid.uuid4()), items=[{"variant_id": tea.pk, "quantity": 1}],
                    discount_type="percent", discount_value="5", payments=[{"method": "cash", "amount": "20"}])
        for change in (dict(customer_id=1), dict(hold_id=1), dict(items=[{"variant_id": other.pk, "quantity": 1}]),
                       dict(items=[{"variant_id": foreign.pk, "quantity": 1}])):
            self.assertEqual(self.api("checkout", dict(data, **change)).status_code, 400)
        self.assertEqual(self.api("preview", data).status_code, 200)
        result = self.api("checkout", data)
        self.assertEqual(result.status_code, 200, result.content)
        sale = Sale.objects.get()
        self.assertEqual(sale.store, self.branch)
        self.assertEqual(sale.cashier, self.user)
        self.assertGreater(sale.manual_discount_total, 0)
        self.assertEqual(self.client.get(result.json()["receipt_url"]).status_code, 200)
        Sale.objects.filter(pk=sale.pk).update(cashier=self.owner)
        self.assertEqual(self.client.get(result.json()["receipt_url"]).status_code, 404)
        self.assertEqual(self.api("checkout", data).status_code, 400)

    def test_setup_plan_discount_and_changed_appointment(self):
        stale = self.client.get(self.editor).context["version"]
        self.save_choices("deny")
        self.client.post(self.editor, dict(action="apply_cashier", cashier_review=stale))
        self.assertNotContains(self.client.get(self.editor), "Apply saved cashier access")
        self.terminal.is_active = False
        self.terminal.save()
        self.assertContains(self.client.get(self.editor), "Setup required")
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("sales:api_terminal_options")).status_code, 403)
        self.terminal.is_active = True
        self.terminal.save()
        self.assertFalse(self.client.get(reverse("sales:pos")).context["config"]["canDiscount"])
        self.assertEqual(self.api("preview", {"discount_value": 5}).status_code, 400)
        sub = BusinessSubscription.objects.get(business=self.biz)
        sub.suspended_modules.add("aes.retail.inventory")
        self.assertEqual(self.client.get(reverse("sales:pos")).status_code, 403)
        sub.suspended_modules.remove("aes.retail.inventory")
        self.appointment.delete()
        self.assertEqual(self.client.get(reverse("sales:pos")).status_code, 403)

    def publish(self, *codes, token=None):
        url = reverse("organization:position_roles", args=[self.biz.pk, self.appointment.position_id])
        token = token or self.client.get(url).context["policy_token"]
        return self.client.post(url, dict(operation="publish", policy_token=token,
                                         confirm="yes", capabilities=list(codes)))

    def override(self, **decisions):
        data = dict.fromkeys(ELIGIBLE_CODES, "inherit")
        data.update(decisions)
        data.update(action="save", version=self.client.get(self.editor).context["version"])
        self.assertRedirects(self.client.post(self.editor, data), self.editor)

    def test_custom_position_live_sidebar_profile_and_revocation(self):
        position = self.appointment.position
        position.title = "Evening coordinator"
        position.save()
        self.override()
        self.assertEqual(self.publish("view_dashboard", "use_pos", "view_inventory").status_code, 302)
        self.client.force_login(self.user)
        page = self.client.get(reverse("accounts:profile"))
        self.assertContains(page, "Evening coordinator", count=2)
        self.assertContains(page, "POS Terminal")
        stock = reverse("accounts:branch_records", args=["inventory"]) + f"?branch={self.branch.pk}"
        self.assertContains(page, stock)
        self.assertEqual(self.client.get(stock).status_code, 200)
        self.assertEqual(self.client.get(reverse("sales:pos")).status_code, 200)
        self.client.force_login(self.owner)
        self.assertEqual(self.publish("view_dashboard").status_code, 302)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(stock).status_code, 403)
        self.assertEqual(self.api("checkout", {}).status_code, 403)
        self.assertNotContains(self.client.get(reverse("accounts:profile")), "POS Terminal")

    def test_individual_allow_deny_and_restore_inheritance(self):
        self.publish("use_pos")
        self.override(use_pos="deny", view_sales="allow")
        page = self.client.get(self.editor)
        self.assertContains(page, "Saved · Deny")
        self.assertEqual(page.context["state"]["live"], {"view_sales"})
        self.override()
        self.assertEqual(self.client.get(self.editor).context["state"]["live"], {"use_pos"})
        self.assertFalse(self.member.permission_overrides.exists())

    def test_stale_personnel_save_and_unknown_capability_fail(self):
        version = self.client.get(self.editor).context["version"]
        self.assertEqual(self.publish("manage_users").status_code, 403)
        self.publish("view_inventory")
        data = dict.fromkeys(ELIGIBLE_CODES, "inherit")
        self.assertContains(self.client.post(self.editor, dict(data, version=version, action="save")),
                            "Reload and review")
        self.assertTrue(self.member.permission_overrides.filter(code="use_pos").exists())

    def test_delegation_cannot_publish_unowned_actions(self):
        from apps.accounts.business_access import add_business_administrator
        from apps.accounts.business_permission_service import replace_business_permissions
        admin = User.objects.create_user("deputy", "deputy@example.test")
        account = add_business_administrator(actor=self.owner, business_entity=self.biz, user=admin)
        replace_business_permissions(actor=self.owner, business_entity=self.biz,
            membership_id=account.pk, codes=["staff_access.manage", "inventory.view"])
        self.publish("view_dashboard")
        self.client.force_login(admin)
        from django.core.exceptions import PermissionDenied
        second = Store.objects.create(business_entity=self.biz, name="Second", code="SECOND")
        with self.assertRaises(PermissionDenied):
            assign_staff_branch(actor=admin, business_entity=self.biz, user=self.user, store=second)
        self.assertEqual(self.publish("use_pos").status_code, 403)
        self.assertEqual(self.publish("view_inventory").status_code, 302)
        self.appointment.position.refresh_from_db()
        self.assertEqual(set(self.appointment.position.access_policy["codes"]), {"view_inventory", "view_dashboard"})

    def platinum(self):
        from apps.core.entitlements import deployment_catalog
        subscription = BusinessSubscription.objects.get(business=self.biz)
        subscription.plan.modules.set(deployment_catalog().keys())
        return subscription

    def test_plan_panels_and_branch_read_boundaries(self):
        from apps.suppliers.models import Supplier
        from apps.purchases.models import PurchaseOrder
        sub = self.platinum()
        url = reverse("organization:position_roles", args=[self.biz.pk, self.appointment.position_id])
        page = self.client.get(url)
        expected = {key: definition["label"] for key, definition in validate(PLUGINS).items()
                    if definition["deployable"] and key != "aes.platform.users"}
        self.assertEqual(page.context["module_count"], len(expected))
        self.assertCountEqual([panel["label"] for panel in page.context["panels"]], expected.values())
        for label in ("Financial obligations", "Funds & Treasury", "E-commerce & Online Ordering"):
            self.assertContains(page, label.replace("&", "&amp;"))
        self.assertNotContains(page, "Platform Users")
        self.assertContains(page, "Edit own expenses")
        self.assertContains(page, "Mail and chat")
        self.assertEqual(self.publish("view_purchases", "view_customers", "view_suppliers",
                                      "view_promotions", "view_reports").status_code, 302)
        PurchaseOrder.objects.create(warehouse=self.floor, supplier=Supplier.objects.create(name="Local Vendor", business_entity=self.biz))
        PurchaseOrder.objects.create(warehouse=self.floor, supplier=Supplier.objects.create(name="Unassigned Vendor"))
        other = Store.objects.create(business_entity=self.biz, name="Elsewhere", code="OTH")
        remote = Warehouse.objects.create(store=other, name="Remote", code="RM")
        PurchaseOrder.objects.create(warehouse=remote, supplier=Supplier.objects.create(name="Remote Vendor", business_entity=self.biz))
        self.client.force_login(self.user)
        for module in ("suppliers", "purchases", "customers", "promotions", "reports"):
            link = reverse("accounts:branch_records", args=[module])
            result = self.client.get(link, {"branch": self.branch.pk})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(self.client.get(link, {"branch": other.pk}).status_code, 403)
            if module == "suppliers":
                self.assertContains(result, "Local Vendor")
                self.assertNotContains(result, "Remote Vendor")
                self.assertNotContains(result, "Unassigned Vendor")
        export = {"branch": self.branch.pk, "export": "csv"}
        self.assertEqual(self.client.get(link, export).status_code, 403)
        self.client.force_login(self.owner)
        self.override(export_sales_summary="allow")
        self.client.force_login(self.user)
        self.assertContains(self.client.get(link, export), "Sales before returns")
        sub.suspended_modules.add("aes.retail.reports")
        self.assertEqual(self.client.get(link, export).status_code, 403)

    def test_expense_permissions_and_ownership(self):
        from apps.expenses.models import Expense, ExpenseCategory
        self.platinum()
        self.publish("view_expenses", "create_expense", "edit_own_expense")
        self.client.force_login(self.user)
        category = ExpenseCategory.objects.create(name="Staff supplies", business_entity=self.biz)
        url = reverse("accounts:staff_expense") + f"?branch={self.branch.pk}"
        self.assertEqual(self.client.get(url).status_code, 200)
        data = dict(amount="100", category=category.pk, expense_date="2025-03-04", store=999)
        unassigned = ExpenseCategory.objects.create(name="Legacy supplies")
        self.assertEqual(self.client.post(url, dict(data, category=unassigned.pk)).status_code, 200)
        self.assertFalse(Expense.objects.exists())
        result = self.client.post(url, data)
        self.assertEqual(result.status_code, 302)
        self.assertContains(self.client.get(result.url), "Staff supplies")
        obj = Expense.objects.get()
        self.assertEqual(obj.created_by, self.user)
        self.assertEqual(obj.store, self.branch)
        edit = reverse("accounts:staff_expense_edit", args=[obj.pk]) + f"?branch={self.branch.pk}"
        self.assertEqual(self.client.post(edit, dict(data, amount="125")).status_code, 302)
        obj.refresh_from_db()
        self.assertEqual(obj.amount, 125)
        Expense.objects.filter(pk=obj.pk).update(created_by=self.owner)
        self.assertEqual(self.client.post(edit, data).status_code, 404)
        self.client.force_login(self.owner)
        self.override(view_expenses="deny")
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(url, data).status_code, 403)

    def test_hold_and_resume_are_independent_and_scoped(self):
        from apps.sales.models import SuspendedSale
        product = Product.objects.create(business_entity=self.biz, name="Tea", category=Category.objects.create(name="Drinks", code="DR"),
            base_unit=UnitOfMeasurement.objects.create(name="Piece", abbreviation="pc"))
        tea = ProductVariant.objects.create(product=product, sku="TEA1", selling_price=10, cost_price=3)
        StockLevel.objects.create(variant=tea, warehouse=self.floor, quantity=5)
        self.publish("hold_sale", "view_products")
        self.client.force_login(self.user)
        self.assertEqual(self.api("terminal_acquire", {"terminal_id": self.terminal.pk}).status_code, 200)
        data = dict(key=str(uuid.uuid4()), items=[{"variant_id": tea.pk, "quantity": 1}],
                    payments=[{"method": "cash", "amount": "10"}])
        result = self.api("hold", data)
        self.assertEqual(result.status_code, 200, result.content)
        held = SuspendedSale.objects.get()
        url = reverse("sales:pos") + f"?hold={held.pk}"
        catalog = reverse("accounts:branch_records", args=["catalog"]) + f"?branch={self.branch.pk}"
        self.assertTrue(self.api("terminal_release", {
            "terminal_id": self.terminal.pk, "token": self.client.session["pos_terminal_token"]}).json()["ok"])
        self.assertNotContains(self.client.get(catalog), "Unit cost")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(reverse("sales:hold_list")).status_code, 403)
        self.client.force_login(self.owner)
        self.publish("resume_sale", "view_products", "view_cost_price")
        self.client.force_login(self.user)
        self.assertContains(self.client.get(catalog), "Unit cost")
        self.assertContains(self.client.get(reverse("sales:hold_list")), "My held sales")
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.api("hold", data).status_code, 403)
        self.assertEqual(self.api("terminal_acquire", {"terminal_id": self.terminal.pk}).status_code, 200)
        SuspendedSale.objects.filter(pk=held.pk).update(cashier=self.owner)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.api("checkout", dict(data, hold_id=held.pk)).status_code, 400)
        SuspendedSale.objects.filter(pk=held.pk).update(cashier=self.user)
        self.assertEqual(self.api("checkout", dict(data, hold_id=held.pk)).status_code, 200)
        self.assertFalse(SuspendedSale.objects.exists())

    def test_scoped_stock_tools_and_revocation(self):
        from apps.inventory.models import StockCount
        product = Product.objects.create(business_entity=self.biz, name="Tea", category=Category.objects.create(name="Drinks", code="DR"),
            base_unit=UnitOfMeasurement.objects.create(name="Piece", abbreviation="pc"))
        tea = ProductVariant.objects.create(product=product, sku="TEA1", selling_price=10)
        level = StockLevel.objects.create(variant=tea, warehouse=self.floor, quantity=5)
        second = Warehouse.objects.create(store=self.branch, name="Shelf", code="SH")
        foreign = Store.objects.create(business_entity=self.biz, name="Other branch", code="OTH")
        outside = Warehouse.objects.create(store=foreign, name="Remote", code="RM")
        self.publish("view_inventory", "adjust_stock", "transfer_stock", "start_count")
        self.client.force_login(self.user)
        def url(action):
            return reverse("accounts:staff_stock", args=[action]) + f"?branch={self.branch.pk}"
        for action in ("adjust", "transfer", "count"):
            self.assertNotContains(self.client.get(url(action)), "Remote")
        data = dict(variant=tea.pk, quantity="2", note="Correction", action="add", warehouse=outside.pk)
        self.assertEqual(self.client.post(url("adjust"), data).status_code, 200)
        self.assertEqual(self.client.post(url("adjust"), dict(data, warehouse=self.floor.pk)).status_code, 302)
        level.refresh_from_db()
        self.assertEqual(level.quantity, 7)
        transfer = dict(variant=tea.pk, quantity="1", from_warehouse=self.floor.pk, to_warehouse=outside.pk)
        self.assertEqual(self.client.post(url("transfer"), transfer).status_code, 200)
        self.assertEqual(self.client.post(url("transfer"), dict(transfer, to_warehouse=second.pk)).status_code, 302)
        self.assertEqual(StockLevel.objects.get(warehouse=second, variant=tea).quantity, 1)
        self.assertFalse(StockLevel.objects.filter(warehouse=outside).exists())
        self.assertEqual(self.client.post(url("count"), dict(warehouse=second.pk)).status_code, 302)
        self.assertEqual(StockCount.objects.get().warehouse, second)
        self.client.force_login(self.owner)
        self.override(view_inventory="deny")
        self.client.force_login(self.user)
        for action in ("adjust", "transfer", "count"):
            self.assertEqual(self.client.post(url(action), data).status_code, 403)

    def test_order_submission_approval_and_stale_review(self):
        from apps.purchases.models import PurchaseOrder
        from apps.suppliers.models import Supplier
        self.platinum()
        product = Product.objects.create(business_entity=self.biz, name="Tea", category=Category.objects.create(name="Drinks", code="DR"),
            base_unit=UnitOfMeasurement.objects.create(name="Piece", abbreviation="pc"))
        tea = ProductVariant.objects.create(product=product, sku="TEA1", selling_price=10)
        po = PurchaseOrder.objects.create(warehouse=self.floor, supplier=Supplier.objects.create(name="Vendor", business_entity=self.biz))
        po.items.create(variant=tea, unit=product.base_unit, quantity=1, unit_cost=5)
        url = reverse("accounts:staff_order", args=[po.pk]) + f"?branch={self.branch.pk}"
        self.publish("view_purchases", "submit_purchase")
        self.client.force_login(self.user)
        product.business_entity = None
        product.save(update_fields=["business_entity"])
        self.assertEqual(self.client.get(url).status_code, 404)
        product.business_entity = self.biz
        product.save(update_fields=["business_entity"])
        page = self.client.get(url)
        self.assertNotContains(page, "Unit cost")
        self.assertEqual(self.client.post(url, dict(action="submit_purchase", review=page.context["review"])).status_code, 302)
        po.refresh_from_db()
        self.assertEqual(po.status, "pending")
        self.assertEqual(self.client.post(url, dict(action="approve_purchases")).status_code, 403)
        self.client.force_login(self.owner)
        self.publish("view_purchases", "approve_purchases")
        self.client.force_login(self.user)
        data = dict(action="approve_purchases", review=self.client.get(url).context["review"])
        po.items.update(quantity=2)
        self.client.post(url, data)
        po.refresh_from_db()
        self.assertEqual(po.status, "pending")
        self.client.post(url, dict(data, review=self.client.get(url).context["review"]))
        po.refresh_from_db()
        self.assertEqual(po.status, "approved")
