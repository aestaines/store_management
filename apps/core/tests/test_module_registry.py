import json
from dataclasses import replace
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

from apps.accounts.business_permissions import DELEGABLE_PERMISSIONS
from apps.accounts.roles import MODULE_PERMISSIONS
from apps.core.models import RegisteredModule
from apps.core.registry import PLUGINS, synchronize, validate


class RegistryTests(TestCase):
    def test_command_is_preview_by_default_and_apply_is_idempotent(self):
        output = StringIO()
        call_command("sync_module_registry", stdout=output)
        self.assertIn("create aes.retail.pos", output.getvalue())
        self.assertFalse(RegisteredModule.objects.exists())
        call_command("sync_module_registry", "--apply", stdout=output)
        self.assertFalse(RegisteredModule.objects.filter(visible=True).exists())
        self.assertEqual(synchronize(dry_run=False), [])
        self.assertEqual(RegisteredModule.objects.count(), len(validate(PLUGINS)))

    def test_upgrade_preserves_presentation_and_retirement_keeps_rows(self):
        synchronize(dry_run=False)
        platform, retail = PLUGINS
        pos = RegisteredModule.objects.get(pk="aes.retail.pos")
        pos.label_override, pos.sort_order, pos.visible = "Till", 17, True
        pos.save()
        synchronize((platform, replace(retail, version="1.2.0")), dry_run=False)
        pos.refresh_from_db()
        self.assertEqual(pos.definition["version"], "1.2.0")
        self.assertEqual((pos.label_override, pos.sort_order, pos.visible), ("Till", 17, True))
        keys = {f"{retail.key}.{m.key}" for m in retail.modules}
        self.assertCountEqual(synchronize((platform,)), [("disable", key) for key in keys])
        pos.refresh_from_db()
        self.assertTrue(pos.available)
        synchronize((platform,), dry_run=False)
        pos.refresh_from_db()
        self.assertFalse(pos.available)
        self.assertFalse(RegisteredModule.objects.filter(pk__in=keys, available=True).exists())
        synchronize(dry_run=False)
        pos.refresh_from_db()
        self.assertTrue(pos.available)
        self.assertEqual(pos.label_override, "Till")
        self.assertEqual(RegisteredModule.objects.filter(pk__in=keys, available=True).count(), len(keys))

    def test_invalid_manifest_never_applies_partial_changes(self):
        platform, retail = PLUGINS
        pos = retail.modules[0]
        for invalid in (
            replace(pos, key="Bad-key"),
            replace(pos, delegates=(("missing", "inventory.view"),)),
            replace(pos, delegates=(("open", "accounts.use_pos"),)),
            replace(pos, delegates=(("open", "sales.view"), ("open", "reports.view"))),
            replace(pos, setup=("unknown",)),
            replace(pos, setup=("branch", "branch")),
            replace(pos, route="sales:missing_route"),
            replace(pos, route="dashboard:index"),
            replace(pos, actions=(("view", "accounts.unknown"),)),
            replace(pos, actions=pos.actions * 2),
            replace(pos, requires=("aes.unknown.missing",)),
            replace(pos, requires=("aes.retail.pos",)),
        ):
            with self.subTest(module=invalid), self.assertRaises(ValueError):
                synchronize((platform, replace(retail, modules=(invalid, *retail.modules[1:]))), dry_run=False)
        self.assertFalse(RegisteredModule.objects.exists())

    def test_duplicate_ownership_and_missing_protected_module(self):
        platform, retail = PLUGINS
        for plugins in ((), (retail,), (platform, platform),
                        (platform, replace(retail, modules=retail.modules * 2))):
            with self.assertRaises(ValueError):
                synchronize(plugins, dry_run=False)

    def test_cross_plugin_dependency_and_cycle(self):
        platform, retail = PLUGINS
        help_module = replace(platform.modules[0], requires=("aes.retail.pos",))
        platform = replace(platform, modules=(help_module,))
        validate((platform, retail))
        pos = replace(retail.modules[0], requires=("aes.platform.help",))
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            validate((platform, replace(retail, modules=(pos, *retail.modules[1:]))))

    def test_write_failure_rolls_back_previous_changes(self):
        original = RegisteredModule.save

        def fail_second(row, *args, **kwargs):
            if row.pk == "aes.platform.help":
                raise RuntimeError("Simulated write failure")
            return original(row, *args, **kwargs)

        with patch.object(RegisteredModule, "save", fail_second), self.assertRaises(RuntimeError):
            synchronize(dry_run=False)
        self.assertFalse(RegisteredModule.objects.exists())

    def test_manifest_covers_both_permission_catalogs_without_database_access(self):
        output = StringIO()
        with self.assertNumQueries(0):
            call_command("sync_module_registry", "--manifest", stdout=output)
        manifest = json.loads(output.getvalue())
        modules = manifest["modules"]
        legacy = {code for item in modules.values() for code in item["actions"].values() if code}
        delegates = {code for item in modules.values() for code in item["delegates"].values()}
        self.assertEqual(legacy, {"accounts." + code for code, _ in MODULE_PERMISSIONS})
        self.assertEqual(delegates, DELEGABLE_PERMISSIONS)
        self.assertIn("terminal", modules["aes.retail.pos"]["setup"])
        self.assertNotIn("primary_branch", modules["aes.platform.organization"]["setup"])
        self.assertIsNone(modules["aes.retail.sales"]["actions"]["approve_return"])
        self.assertEqual(modules["aes.retail.sales"]["actions"]["return"], "accounts.manage_sales_returns")

    def test_invalid_plugin_metadata_and_protected_core(self):
        platform, retail = PLUGINS
        for invalid in (replace(retail, publisher=" "), replace(retail, status="unknown"),
                        replace(retail, contract_version=2)):
            with self.assertRaises(ValueError):
                synchronize((platform, invalid), dry_run=False)
        with self.assertRaisesRegex(ValueError, "Protected"):
            synchronize((replace(platform, status="retired"), retail), dry_run=False)
        self.assertFalse(RegisteredModule.objects.exists())

    def test_maintenance_disables_transitive_dependents_and_preserves_rows(self):
        platform, retail = PLUGINS
        catalog = next(m for m in retail.modules if m.key == "catalog")
        vendor = replace(retail, key="example.vendor", modules=(catalog,))
        remaining = tuple(
            replace(m, requires=tuple("example.vendor.catalog" if dep == "aes.retail.catalog" else dep
                                      for dep in m.requires))
            for m in retail.modules if m != catalog
        )
        retail = replace(retail, modules=remaining)
        synchronize((platform, retail, vendor), dry_run=False)
        down = (platform, retail, replace(vendor, status="maintenance"))
        self.assertIn(("disable", "aes.retail.pos"), synchronize(down))
        synchronize(down, dry_run=False)
        self.assertFalse(RegisteredModule.objects.get(pk="aes.retail.pos").available)
        self.assertTrue(RegisteredModule.objects.get(pk="aes.retail.customers").available)
        self.assertEqual(synchronize(down), [])
        self.assertIn(("enable", "aes.retail.pos"), synchronize((platform, retail, vendor), dry_run=False))

    def test_unreleased_plugins_stay_unavailable(self):
        platform, retail = PLUGINS
        for status in ("planned", "development", "testing", "beta", "maintenance", "retired"):
            with self.subTest(status=status):
                definitions = validate((platform, replace(retail, status=status)))
                self.assertFalse(definitions["aes.retail.pos"]["deployable"])
                self.assertTrue(definitions["aes.platform.help"]["deployable"])
