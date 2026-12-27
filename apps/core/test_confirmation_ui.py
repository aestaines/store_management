"""Keep browser-native confirmation prompts out of first-party UI code."""
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class ConfirmationUiTests(SimpleTestCase):
    def test_no_native_confirm_calls(self):
        root = Path(settings.BASE_DIR)
        prompts = []
        for folder in ("apps", "templates", "static"):
            for path in (root / folder).rglob("*"):
                if path.suffix not in {".html", ".js", ".mjs"} or "vendor" in path.parts:
                    continue
                source = path.read_text(encoding="utf-8")
                for match in re.finditer(r"\bconfirm\s*\(", source):
                    line = source.count("\n", 0, match.start()) + 1
                    prompts.append(f"{path.relative_to(root)}:{line}")
        self.assertEqual(prompts, [], "Use the shared confirmation dialog instead.")
