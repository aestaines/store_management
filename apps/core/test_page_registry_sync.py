from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from apps.core.models import PageRoute, RegisteredModule, RegisteredPage
from apps.core.page_registry import PAGES, Page


class PageRegistrySyncTests(TestCase):
    def setUp(self):
        for key in {page.module for page in PAGES}:
            RegisteredModule.objects.create(key=key, plugin=key.rsplit(".", 1)[0], definition={})

    def sync(self, apply=False):
        output = StringIO()
        call_command("sync_page_registry", apply=apply, stdout=output)
        return output.getvalue()

    def test_preview_is_read_only(self):
        self.assertIn("Preview", self.sync())
        self.assertFalse(RegisteredPage.objects.exists())
        self.assertFalse(PageRoute.objects.exists())

    def test_apply_is_idempotent_and_inactive(self):
        self.sync(True)
        self.assertEqual(RegisteredPage.objects.count(), len(PAGES))
        self.assertEqual(PageRoute.objects.count(), sum(len(p.routes) for p in PAGES))
        self.assertFalse(RegisteredPage.objects.filter(is_active=True).exists())
        self.assertIn("Applied 0 change(s)", self.sync(True))

    def test_missing_module_prevents_writes(self):
        RegisteredModule.objects.filter(pk=PAGES[0].module).delete()
        with self.assertRaises(CommandError):
            self.sync(True)
        self.assertFalse(RegisteredPage.objects.exists())

    def test_route_reassignment_is_rejected(self):
        self.sync(True)
        page = PAGES[0]
        replacement = Page("replacement.test", page.module, "Replacement", page.routes, page.slug)
        with patch("apps.core.management.commands.sync_page_registry.PAGES", (replacement,)):
            with self.assertRaises(CommandError):
                self.sync(True)
        self.assertTrue(RegisteredPage.objects.filter(pk=page.key).exists())
        self.assertFalse(RegisteredPage.objects.filter(pk=replacement.key).exists())

    def test_obsolete_page_is_retained_but_deactivated(self):
        self.sync(True)
        page = PAGES[0]
        RegisteredPage.objects.filter(pk=page.key).update(is_active=True)
        with patch("apps.core.management.commands.sync_page_registry.PAGES", PAGES[1:]):
            self.sync(True)
        self.assertFalse(RegisteredPage.objects.get(pk=page.key).is_active)
        self.assertFalse(PageRoute.objects.filter(page_id=page.key).exists())

    def test_active_page_route_expansion_is_rejected(self):
        self.sync(True)
        page = PAGES[0]
        RegisteredPage.objects.filter(pk=page.key).update(is_active=True)
        expanded = Page(page.key, page.module, page.label, page.routes + ("test:new_route",), page.slug)
        before = list(PageRoute.objects.order_by("pk").values())
        with patch("apps.core.management.commands.sync_page_registry.PAGES", (expanded,) + PAGES[1:]):
            for apply in (False, True):
                with self.assertRaisesMessage(CommandError, "Review route expansion"):
                    self.sync(apply)
        self.assertEqual(list(PageRoute.objects.order_by("pk").values()), before)
        self.assertTrue(RegisteredPage.objects.get(pk=page.key).is_active)

    def test_reviewed_expense_upgrade_preserves_grants_and_activation(self):
        from apps.accounts.business_access import create_business_entity
        from apps.accounts.models import User
        from apps.organization.models import JobPosition, JobPositionPageAccess
        from apps.core.management.commands.register_expense_request_routes import BASE, PAGE, REQUESTS

        self.sync(True)
        page = RegisteredPage.objects.get(pk=PAGE)
        page.is_active = True
        page.save(update_fields=["is_active"])
        owner = User.objects.create_user(username="expense-upgrade-owner", email="expense-upgrade@example.test")
        business = create_business_entity(owner=owner, code="EXPUP", registered_name="Expense Upgrade")
        position = JobPosition.objects.create(business_entity=business, code="clerk", title="Clerk")
        grant = JobPositionPageAccess.objects.create(position=position, page=page, is_allowed=True)
        additions = PageRoute.objects.filter(route_name__in=REQUESTS)
        additions.delete()
        with self.assertRaisesMessage(CommandError, "register_expense_request_routes"):
            self.sync(True)

        def upgrade(apply=False):
            out = StringIO()
            call_command("register_expense_request_routes", apply=apply, stdout=out)
            return out.getvalue()

        self.assertIn("Preview 2 expense request route(s)", upgrade())
        self.assertFalse(additions.exists())
        # A route owned by another page must never be reassigned or partially upgraded.
        other = RegisteredPage.objects.get(pk="settings.expense_categories")
        conflict = PageRoute.objects.create(page=other, route_name="expenses:request_submit", slug="")
        with self.assertRaisesMessage(CommandError, "Unexpected route ownership"):
            upgrade(True)
        self.assertEqual(additions.count(), 1)
        conflict.delete()
        # Existing base routes are mandatory; the reviewed command cannot repair a different expansion.
        base = PageRoute.objects.get(page=page, route_name="expenses:expense_list")
        base.delete()
        with self.assertRaisesMessage(CommandError, "missing base Expenses routes"):
            upgrade(True)
        PageRoute.objects.create(page=page, route_name="expenses:expense_list", slug="")
        extra = PageRoute.objects.create(page=page, route_name="expenses:unreviewed", slug="")
        with self.assertRaisesMessage(CommandError, "Unexpected route ownership"):
            upgrade(True)
        extra.delete()
        with patch("apps.core.management.commands.register_expense_request_routes.ROUTE_ACTIONS", {}):
            with self.assertRaisesMessage(CommandError, "permission mapping changed"):
                upgrade(True)
        self.assertFalse(additions.exists())
        self.assertIn("Applied 2 expense request route(s)", upgrade(True))
        self.assertIn("Applied 0 expense request route(s)", upgrade(True))
        self.assertEqual(set(page.routes.values_list("route_name", flat=True)), BASE | set(REQUESTS))
        page.refresh_from_db()
        grant.refresh_from_db()
        self.assertTrue(page.is_active)
        self.assertTrue(grant.is_allowed)
        self.assertEqual(grant.page_id, PAGE)
        self.assertIn("Applied 0 change(s)", self.sync(True))

    def test_inactive_page_with_retained_permissions_rejects_expansion(self):
        from apps.accounts.business_access import create_business_entity, add_business_administrator
        from apps.accounts.models import User, BusinessEntityStaffMembership
        from apps.core.models import AdministratorPageGrant
        from apps.organization.models import JobPosition, JobPositionPageAccess, PersonnelPageOverride

        self.sync(True)
        owner = User.objects.create_user(username="owner", email="owner@example.test")
        worker = User.objects.create_user(username="worker", email="worker@example.test")
        admin = User.objects.create_user(username="delegate", email="delegate@example.test")
        business = create_business_entity(owner=owner, code="ONE", registered_name="One")
        add_business_administrator(actor=owner, business_entity=business, user=admin)
        from apps.accounts.models import BusinessEntityMembership
        membership = BusinessEntityMembership.objects.get(business_entity=business, user=admin)
        staff = BusinessEntityStaffMembership.objects.create(
            business_entity=business, user=worker, created_by=owner,
            employee_id="EMP001", lifecycle_status="active", is_active=True,
        )
        position = JobPosition.objects.create(business_entity=business, code="cashier", title="Cashier")
        page = PAGES[0]
        expanded = Page(page.key, page.module, page.label, page.routes + ("test:new_route",), page.slug)
        before = list(PageRoute.objects.order_by("pk").values())
        cases = (
            (JobPositionPageAccess, {"position": position, "is_allowed": True}),
            (PersonnelPageOverride, {"membership": staff, "decision": "allow"}),
            (AdministratorPageGrant, {"membership": membership}),
        )
        with patch("apps.core.management.commands.sync_page_registry.PAGES", (expanded,) + PAGES[1:]):
            for model, fields in cases:
                with self.subTest(model=model.__name__):
                    grant = model.objects.create(page_id=page.key, **fields)
                    for apply in (False, True):
                        with self.assertRaisesMessage(CommandError, "inactive page with retained grants"):
                            self.sync(apply)
                    self.assertEqual(list(PageRoute.objects.order_by("pk").values()), before)
                    self.assertTrue(model.objects.filter(pk=grant.pk).exists())
                    grant.delete()
            self.sync(True)
        self.assertTrue(PageRoute.objects.filter(page_id=page.key, route_name="test:new_route").exists())
        self.assertFalse(RegisteredPage.objects.get(pk=page.key).is_active)


class CombinedRegistryPreviewTests(TestCase):
    def test_fresh_database_preview_never_executes_write_sql(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.assertFalse(RegisteredModule.objects.exists())
        output = StringIO()
        with CaptureQueriesContext(connection) as queries:
            call_command("sync_module_registry", menus=True, pages=True, stdout=output)
        writes = [query["sql"] for query in queries.captured_queries
                  if query["sql"].lstrip().upper().startswith(
                      ("INSERT ", "UPDATE ", "DELETE ", "REPLACE ", "CREATE ", "ALTER ", "DROP "))]
        self.assertEqual(writes, [])
        self.assertIn("Register inactive page", output.getvalue())
        self.assertFalse(RegisteredModule.objects.exists())
        self.assertFalse(RegisteredPage.objects.exists())
        self.assertFalse(PageRoute.objects.exists())

    def test_prospective_preview_cannot_apply(self):
        with self.assertRaisesMessage(CommandError, "preview-only"):
            call_command("sync_page_registry", apply=True, prospective_modules=True, stdout=StringIO())
        self.assertFalse(RegisteredPage.objects.exists())

    def test_combined_apply_registers_inactive_pages_and_is_idempotent(self):
        call_command("sync_module_registry", pages=True, apply=True, stdout=StringIO())
        self.assertEqual(RegisteredPage.objects.count(), len(PAGES))
        self.assertFalse(RegisteredPage.objects.filter(is_active=True).exists())
        output = StringIO()
        call_command("sync_module_registry", pages=True, apply=True, stdout=output)
        self.assertIn("Applied 0 change(s). No grants assigned.", output.getvalue())
