from dataclasses import replace
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase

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
        synchronize((platform, replace(retail, version="1.1.0")), dry_run=False)
        pos.refresh_from_db()
        self.assertEqual(pos.definition["version"], "1.1.0")
        self.assertEqual((pos.label_override, pos.sort_order, pos.visible), ("Till", 17, True))
        self.assertEqual(synchronize((platform,)), [("disable", pos.pk)])
        pos.refresh_from_db()
        self.assertTrue(pos.available)
        synchronize((platform,), dry_run=False)
        pos.refresh_from_db()
        self.assertFalse(pos.available)
        synchronize(dry_run=False)
        pos.refresh_from_db()
        self.assertTrue(pos.available)
        self.assertEqual(pos.label_override, "Till")

    def test_invalid_manifest_never_applies_partial_changes(self):
        platform, retail = PLUGINS
        pos = retail.modules[0]
        for invalid in (
            replace(pos, key="Bad-key"),
            replace(pos, route="sales:missing_route"),
            replace(pos, route="dashboard:index"),
            replace(pos, actions=(("view", "accounts.unknown"),)),
            replace(pos, actions=pos.actions * 2),
            replace(pos, requires=("aes.unknown.missing",)),
            replace(pos, requires=("aes.retail.pos",)),
        ):
            with self.subTest(module=invalid), self.assertRaises(ValueError):
                synchronize((platform, replace(retail, modules=(invalid,))), dry_run=False)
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
            validate((platform, replace(retail, modules=(pos,))))

    def test_write_failure_rolls_back_previous_changes(self):
        original = RegisteredModule.save

        def fail_second(row, *args, **kwargs):
            if row.pk == "aes.platform.help":
                raise RuntimeError("Simulated write failure")
            return original(row, *args, **kwargs)

        with patch.object(RegisteredModule, "save", fail_second), self.assertRaises(RuntimeError):
            synchronize(dry_run=False)
        self.assertFalse(RegisteredModule.objects.exists())
