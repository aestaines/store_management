from dataclasses import replace
from unittest import TestCase

from .application_registry import APPLICATIONS, validate_applications
from .module_manifests import PLUGINS


class ApplicationRegistryTests(TestCase):
    def setUp(self):
        self.modules = {
            f"{plugin.key}.{module.key}": {}
            for plugin in PLUGINS for module in plugin.modules
        }
        self.app = APPLICATIONS[0]

    def test_builtin_metadata_is_valid_and_deterministic(self):
        result = validate_applications(APPLICATIONS, self.modules)
        self.assertEqual(len(result), len(APPLICATIONS))
        self.assertEqual(result, validate_applications(tuple(reversed(APPLICATIONS)), self.modules))
        self.assertEqual(list(result), list(validate_applications(tuple(reversed(APPLICATIONS)), self.modules)))
        self.assertEqual(next(iter(result)), "retail_pos")

    def test_duplicate_application_rejected(self):
        with self.assertRaises(ValueError):
            validate_applications((self.app, self.app), self.modules)

    def test_invalid_metadata_rejected(self):
        for changes in (
            {"key": "../pos"}, {"label": " "}, {"description": ""},
            {"icon": "<script>"}, {"order": -1}, {"order": True},
            {"status": "released"}, {"modules": ()},
            {"modules": ("unknown.module",)},
            {"modules": ("aes.platform.users",)},
            {"modules": (self.app.modules[0], self.app.modules[0])},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_applications((replace(self.app, **changes),), self.modules)

    def test_planned_application_can_have_no_modules(self):
        app = replace(self.app, status="planned", modules=())
        self.assertEqual(validate_applications((app,), self.modules)[app.key], app)

    def test_validation_does_not_modify_module_definitions(self):
        original = self.modules.copy()
        validate_applications(APPLICATIONS, self.modules)
        self.assertEqual(self.modules, original)


    def test_ecommerce_is_registered_but_not_yet_deployable(self):
        result = validate_applications(APPLICATIONS, self.modules)
        commerce = result["ecommerce"]
        self.assertEqual(commerce.status, "planned")
        self.assertEqual(commerce.modules, ())
        self.assertFalse(any(key.startswith("aes.commerce.") for key in self.modules))
