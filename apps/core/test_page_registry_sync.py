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
