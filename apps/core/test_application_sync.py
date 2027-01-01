import json
from dataclasses import replace
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from . import application_registry
from .application_registry import APPLICATIONS
from .models import RegisteredModule
from .module_manifests import PLUGINS, SETUP
from .registry import synchronize, validate


class ApplicationSyncTests(TestCase):
    def setUp(self):
        self.before = self.snapshot()

    def snapshot(self):
        return list(RegisteredModule.objects.order_by("key").values())

    def run_sync(self, *flags):
        output = StringIO()
        call_command("sync_module_registry", *flags, stdout=output)
        return output.getvalue()

    def test_read_only_exports_preserve_module_contract(self):
        with self.assertNumQueries(0):
            manifest = json.loads(self.run_sync("--manifest"))
            apps = json.loads(self.run_sync("--applications"))["applications"]
        self.assertEqual(manifest, {"modules": validate(PLUGINS), "setup": SETUP})
        self.assertEqual([app["key"] for app in apps], [
            app.key for app in sorted(APPLICATIONS, key=lambda app: (app.order, app.key))
        ])
        self.assertEqual(apps[0]["modules"], list(APPLICATIONS[0].modules))
        self.assertEqual(self.snapshot(), self.before)

    def test_bad_reference_blocks_preview_exports_and_apply(self):
        invalid = replace(APPLICATIONS[0], modules=("aes.retail.missing",))
        with patch.object(application_registry, "APPLICATIONS", (invalid,)):
            for flags in ((), ("--manifest",), ("--applications",), ("--apply", "--menus", "--pages")):
                with self.subTest(flags=flags), self.assertRaisesMessage(CommandError, "Unknown module"):
                    self.run_sync(*flags)
            with self.assertRaisesMessage(ValueError, "Unknown module"):
                synchronize(dry_run=False)
        self.assertEqual(self.snapshot(), self.before)

    def test_application_export_rejects_mutating_options(self):
        for flag in ("--apply", "--menus", "--pages"):
            with self.subTest(flag=flag), self.assertRaises(CommandError):
                self.run_sync("--applications", flag)
        self.assertEqual(self.snapshot(), self.before)

    def test_apply_is_idempotent_and_preserves_configuration(self):
        self.run_sync()
        self.assertEqual(self.snapshot(), self.before)
        self.run_sync("--apply")
        self.assertTrue(set(validate(PLUGINS)) <= set(RegisteredModule.objects.values_list("key", flat=True)))
        RegisteredModule.objects.filter(pk="aes.retail.pos").update(enabled=False, label_override="Till")
        plans = set(RegisteredModule.objects.get(pk="aes.retail.pos").plans.values_list("pk", flat=True))
        self.assertIn("Applied 0 change(s)", self.run_sync("--apply"))
        pos = RegisteredModule.objects.get(pk="aes.retail.pos")
        self.assertFalse(pos.enabled)
        self.assertEqual(pos.label_override, "Till")
        self.assertSetEqual(set(pos.plans.values_list("pk", flat=True)), plans)

    def test_catalog_reuses_keys_and_deduplicates_in_application_order(self):
        with self.assertNumQueries(0):
            data = json.loads(self.run_sync("--applications"))
        keys = [app["key"] for app in data["applications"]]
        suites = {row["key"]: row["applications"] for row in data["suites"]}
        self.assertIn("inventory", suites["retail"])
        self.assertIn("inventory", suites["supply"])
        self.assertEqual(set(keys), set().union(*suites.values()))
        for industry in data["industries"]:
            expected = set().union(*(suites[key] for key in industry["suites"]))
            self.assertEqual(industry["applications"], [key for key in keys if key in expected])
        self.assertTrue(all(app["status"] in {"planned", "development"} for app in data["applications"]))

    def test_bad_groups_block_sync_before_writes(self):
        from . import application_groups as groups

        for name in ("SUITES", "INDUSTRIES"):
            first = getattr(groups, name)[0]
            for invalid in (
                (first, first), (replace(first, label=" "),), (replace(first, key="Bad!"),),
                (replace(first, members=()),), (replace(first, members=("missing",)),),
                (replace(first, members=first.members * 2),),
            ):
                with self.subTest(name=name, invalid=invalid), patch.object(groups, name, invalid):
                    for flags in ((), ("--apply",), ("--applications",)):
                        with self.assertRaises(CommandError):
                            self.run_sync(*flags)
                    self.assertEqual(self.snapshot(), self.before)
