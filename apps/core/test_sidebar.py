"""The grouped sidebar must only re-present authorized links."""
from html.parser import HTMLParser
from io import StringIO

from django.test import SimpleTestCase, TestCase, override_settings, skipUnlessDBFeature
from django.template.loader import render_to_string
from django.urls import reverse

from .templatetags.sidebar import sidebar_groups


def link(label, href, active=False, cta=False):
    return dict(type="link", label=label, href=href, active=active, cta=cta, icon="fa-circle")


def section(label):
    return dict(type="section", label=label)


class SidebarParser(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.links = []
        self.groups = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and "data-sidebar-link" in attrs:
            self.links.append(attrs)
        if tag == "details" and "data-sidebar-group" in attrs:
            self.groups.append(attrs)


class SidebarGroupingTests(SimpleTestCase):
    def test_grouping_preserves_order_and_authorized_links(self):
        top = link("All Applications", "/apps/")
        active = link("Stock", "/inventory/", active=True)
        inactive = link("Movements", "/movements/")
        cta = link("POS Terminal", "/pos/", cta=True)
        original = [top, section("Empty"), section("Inventory"), active,
                    inactive, section("Custom placement"), cta]
        groups = sidebar_groups(original)
        self.assertEqual(groups[0], top)
        self.assertEqual(groups[1]["links"], [active, inactive])
        self.assertTrue(groups[1]["active"])
        self.assertEqual(groups[2]["links"], [cta])
        self.assertFalse(groups[2]["active"])
        self.assertEqual(len(groups), 3)
        self.assertEqual(original[3], active)

    def test_render_only_authorized_and_open_active_group(self):
        nav = [link("All Applications", "/apps/"), section("Inventory"),
               link("Stock overview", "/inventory/", True), section("Empty"),
               section("Reports"), link("Sales report", "/reports/")]
        output = render_to_string("partials/_sidebar.html", {"nav": nav})
        page = SidebarParser(output)
        self.assertEqual([item["href"] for item in page.links], ["/apps/", "/inventory/", "/reports/"])
        self.assertEqual([item["data-menu-label"] for item in page.groups], ["Inventory", "Reports"])
        self.assertIn("open", page.groups[0])
        self.assertNotIn("open", page.groups[1])
        self.assertEqual(page.links[1]["aria-current"], "page")
        self.assertNotIn("aria-current", page.links[2])
        self.assertIn("Search menu", output)
        self.assertNotIn("Treasury", output)

    def test_duplicate_group_labels_have_separate_state_keys(self):
        groups = sidebar_groups([section("Sales & POS"), link("First", "/first/"),
                                 section("Sales & POS"), link("Second", "/second/")])
        self.assertNotEqual(groups[0]["key"], groups[1]["key"])


# All reviewed feature flags enabled only in the isolated test DB.
FULL_WORKSPACE = dict(
    ERP_BUSINESS_WORKSPACE_ENABLED=True, ERP_INVENTORY_OVERVIEW_PILOT_ENABLED=True,
    ERP_CATALOG_PRODUCTS_PILOT_ENABLED=True, ERP_CATALOG_CONFIG_ENABLED=True,
    ERP_STORE_INVENTORY_ENABLED=True, ERP_STORE_SALES_READ_ENABLED=True,
    ERP_STORE_POS_ENABLED=True, ERP_STORE_PURCHASING_ENABLED=True,
    ERP_STORE_CUSTOMERS_ENABLED=True, ERP_STORE_EXPENSES_ENABLED=True,
    ERP_STORE_PROMOTIONS_ENABLED=True, ERP_STORE_REPORTS_ENABLED=True,
    ERP_TREASURY_ENABLED=True, PAGE_DASHBOARD_PILOT_ENABLED=True,
    OTP_LOGIN_INTEGRATION_ENABLED=False,
)


def full_workspace():
    """Real synthetic owner, with all deployed business modules, not superuser."""
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.utils import timezone
    from apps.accounts.business_access import create_business_entity
    from apps.accounts.models import UserStoreAssignment
    from apps.stores.models import Store, Warehouse, POSTerminal
    from .models import BusinessSubscription, RegisteredPage, ResourceCapability, SubscriptionPlan
    from .entitlements import deployment_catalog

    out = StringIO()
    call_command("sync_module_registry", "--apply", stdout=out)
    call_command("sync_page_registry", "--apply", stdout=out)
    call_command("sync_operational_capabilities", "--apply", stdout=out)
    # Simulate the approved, activated registry in this disposable test DB only.
    RegisteredPage.objects.update(is_active=True)
    ResourceCapability.objects.update(is_active=True)
    owner = get_user_model().objects.create_user(
        username="sidebar-owner", email="owner@example.test", password="Synthetic-sidebar-owner!42",
        first_name="Demo", last_name="Owner",
    )
    business = create_business_entity(owner=owner, code="DEMO", registered_name="Demo Minimart")
    branch = Store.objects.create(business_entity=business, code="MAIN", name="Main Branch")
    Warehouse.objects.create(store=branch, code="FLOOR", name="Sales Floor", is_default=True)
    POSTerminal.objects.create(store=branch, code="POS1", name="Main register")
    UserStoreAssignment.objects.create(user=owner, store=branch, is_active=True)
    owner.store = branch
    owner.save(update_fields=["store"])
    plan = SubscriptionPlan.objects.create(code="full-sidebar", display_name="Demo full access", version=1, is_active=True)
    plan.modules.set(deployment_catalog().keys())
    BusinessSubscription.objects.create(business=business, plan=plan, starts_at=timezone.now(), is_active=True)
    return owner, business, branch, plan


@override_settings(**FULL_WORKSPACE)
@skipUnlessDBFeature("has_select_for_update")
class FullOwnerSidebarTests(TestCase):
    def setUp(self):
        self.owner, self.business, self.branch, self.plan = full_workspace()
        self.client.force_login(self.owner)
        self.client.post(reverse("stores:business_workspace_select"), {"business": self.business.pk})
        self.client.post(reverse("stores:workspace_switch"), {"branch": self.branch.pk})

    def check_page(self, route, expected):
        response = self.client.get(reverse(route))
        self.assertEqual(response.status_code, 200)
        nav = response.context["nav"]
        sidebar = SidebarParser(response.content.decode())
        urls = [item["href"] for item in nav if item["type"] == "link"]
        self.assertEqual([item["href"] for item in sidebar.links], urls)
        for target in expected:
            self.assertIn(reverse(target), urls)
        self.assertNotIn(reverse("core:modules"), urls)
        self.assertNotIn(reverse("accounts:user_list"), urls)
        return sidebar

    def test_full_owner_and_revoked_module(self):
        store = self.check_page("stores:store_management", (
            "catalog:product_list", "inventory:overview", "sales:pos",
            "sales:sale_list", "purchases:order_list", "promotions:list",
            "expenses:request_list", "expenses:expense_list", "reports:index"))
        self.assertGreaterEqual(len(store.groups), 7)
        self.check_page("stores:business_workspace_home", (
            "treasury:index", "treasury:expense_list", "organization:index",
            "accounts:business_user_list", "stores:settings"))
        self.plan.modules.remove("aes.platform.treasury")
        page = self.check_page("stores:business_workspace_home", ("organization:index",))
        self.assertNotIn(reverse("treasury:index"), [item["href"] for item in page.links])
