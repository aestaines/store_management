from django.urls import reverse
from django.utils import timezone

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import (
    BusinessEntityMembership, BusinessEntityStaffMembership, BusinessPermissionGrant, UserStoreAssignment,
)
from apps.core.factories import make_product, make_store, stock_in
from apps.core.models import BusinessSubscription, SubscriptionPlan
from apps.core.notices import inbox, notify_business, personnel_activated
from apps.core.registry import synchronize
from apps.core.testing import RoleTestCase
from apps.expenses.models import Expense, ExpenseCategory


class WorkspaceTests(RoleTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.a = create_business_entity(owner=cls.owner, code="A", registered_name="Alpha")
        cls.b = create_business_entity(owner=cls.owner, code="B", registered_name="Bravo")
        cls.c = create_business_entity(owner=cls.manager, code="C", registered_name="Cedar")
        cls.first, cls.floor = make_store("A1", business_entity=cls.a)
        cls.second, cls.other = make_store("B1", business_entity=cls.b, is_default=False)
        cls.foreign, _ = make_store("C1", business_entity=cls.c, is_default=False)

    def test_scoped_setup(self):
        self.client.force_login(self.owner)
        for page in ("warehouse_create", "pos_terminal_create"):
            url = reverse("stores:" + page)
            response = self.client.get(url)
            self.assertContains(response, "branch-parents")
            self.assertContains(response, "Bravo")
            self.assertNotContains(response, "Cedar")
            response = self.client.post(url, {"business_entity": self.a.pk, "store": self.second.pk,
                                              "name": "Test", "code": "TEST"})
            self.assertIn("store", response.context["form"].errors)
        self.assertEqual(self.client.post(reverse("stores:workspace_switch"),
                                          {"branch": self.foreign.pk}).status_code, 404)
        self.assertFalse(self.client.get(reverse("stores:workspace_search"), {"q": "Cedar"}).json()["results"])

    def test_platform_defaults(self):
        self.client.force_login(self.superuser)
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.second.pk})
        for page in ("store_create", "warehouse_create", "pos_terminal_create"):
            form = self.client.get(reverse("stores:" + page)).context["form"]
            self.assertEqual(str(form["business_entity"].value()), str(self.b.pk))
            if page != "store_create":
                self.assertEqual(form["store"].value(), self.second.pk)
        response = self.client.get(reverse("dashboard:index"))
        self.assertContains(response, "Platform overview")
        self.assertContains(response, "Businesses without a plan")
        self.assertContains(response, "Renewals in 30 days")
        self.assertNotContains(response, "My pending actions")
        self.assertNotContains(response, "Sales today")

    def test_platform_dashboard_billing_and_renewals(self):
        from datetime import timedelta
        from apps.core.models import BillingStatement
        now = timezone.now()
        plan = SubscriptionPlan.objects.create(code="monthly", version=1)
        for business, days in [(self.a, 7), (self.b, -1), (self.c, 60)]:
            subscription = BusinessSubscription.objects.create(
                business=business, plan=plan, starts_at=now - timedelta(days=10), ends_at=now + timedelta(days=days))
            if business == self.a:
                for status, amount in [("open", 100), ("review", 25), ("paid", 70), ("void", 10)]:
                    BillingStatement.objects.create(subscription=subscription, plan=plan, cycle="monthly",
                        due=timezone.localdate() - timedelta(days=1), amount=amount, previous_end=now, status=status)
        self.client.force_login(self.superuser)
        response = self.client.get(reverse("dashboard:index"))
        self.assertEqual(response.context["outstanding"], 125)
        self.assertEqual(response.context["renewal_count"], 1)
        self.assertEqual(response.context["renewals"][0].business, self.a)
        counts = {row[0]: row[1] for row in response.context["platform_work"]}
        self.assertEqual(counts["Overdue statements"], 1)
        self.assertEqual(counts["Expired subscriptions"], 1)
        self.assertContains(response, "?status=review")

    def test_dashboard_scope_and_subscription(self):
        synchronize(dry_run=False)
        plan = SubscriptionPlan.objects.create(code="inventory", version=1)
        plan.modules.set(["aes.retail.catalog", "aes.retail.inventory"])
        sub = BusinessSubscription.objects.create(business=self.b, plan=plan, starts_at=timezone.now())
        self.owner.store = self.first
        self.owner.save()
        UserStoreAssignment.objects.create(user=self.owner, store=self.first)
        assignment = UserStoreAssignment.objects.create(user=self.owner, store=self.second)
        from apps.inventory.models import StockLevel, StockMovement
        first_item = make_product(business_entity=self.a)
        second_item = make_product(business_entity=self.b)
        stock_in(first_item, self.floor, 99)
        stock_in(second_item, self.other, 2)
        # Historical rows with a mismatched business must not affect the dashboard.
        StockLevel.objects.create(warehouse=self.other, variant=first_item, quantity=1)
        StockMovement.objects.create(warehouse=self.other, variant=first_item, quantity=1,
                                     balance_after=1, movement_type=StockMovement.Type.OPENING)
        self.client.force_login(self.owner)
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.second.pk})
        url = reverse("dashboard:index")
        ctx = self.client.get(url).context
        self.assertFalse(ctx["can_sales"])
        self.assertTrue(ctx["can_inventory"])
        self.assertEqual(ctx["stock_status"], {"low": 1, "out": 0})
        self.assertEqual(ctx["valuation"], 120)
        self.assertEqual([m.variant_id for m in ctx["recent_movements"]], [second_item.pk])
        self.assertNotIn("expenses_month", ctx)
        category = ExpenseCategory.objects.create(name="Sample expense")
        Expense.objects.create(store=self.first, category=category, amount=500, expense_date=timezone.localdate())
        Expense.objects.create(store=self.second, category=category, amount=200, expense_date=timezone.localdate())
        plan.modules.add("aes.retail.expenses")
        self.assertEqual(self.client.get(url).context["expenses_month"], 200)
        self.owner.refresh_from_db()
        self.assertEqual(self.owner.store_id, self.first.pk)
        sub.suspended_modules.add("aes.retail.catalog")
        self.assertFalse(self.client.get(url).context["can_inventory"])
        sub.suspended_modules.clear()
        assignment.delete()
        self.assertFalse(self.client.get(url).context["can_inventory"])

    def test_personnel_inbox(self):
        member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.a, created_by=self.owner, user=self.cashier, role="Cashier")
        personnel_activated(member)
        notice = inbox(self.owner).get()
        self.client.force_login(self.manager)
        read = reverse("core:notice_read", args=[notice.pk])
        self.assertEqual(self.client.post(read).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(read).status_code, 405)
        self.client.post(read)
        self.assertIsNotNone(inbox(self.owner).get().read_at)
        self.client.post(reverse("core:notice_unread", args=[notice.pk]))
        self.assertIsNone(inbox(self.owner).get().read_at)
        self.assertRedirects(self.client.post(reverse("core:open_notice", args=[notice.pk])),
                             reverse("accounts:personnel_list") + f"?business={self.a.pk}")

    def test_delegation_is_checked_again_when_opening_notices(self):
        membership = BusinessEntityMembership.objects.create(
            user=self.manager, business_entity=self.a, role="administrator")
        grant = BusinessPermissionGrant.objects.create(membership=membership, code="personnel.manage")
        notify_business(self.a, "personnel", "Activation", "New staff")
        notify_business(self.a, "subscription", "Plan updated", "Changes")
        self.assertEqual(inbox(self.manager).get().module, "personnel")
        self.assertEqual(inbox(self.owner).count(), 2)
        grant.delete()
        self.assertFalse(inbox(self.manager).exists())
        self.client.force_login(self.owner)
        notice = inbox(self.owner).get(module="subscription")
        self.assertRedirects(self.client.post(reverse("core:open_notice", args=[notice.pk])),
                             reverse("core:my_subscription"))
