"""Local shortcuts: python quicktest.py inventory | python quicktest.py ui --grep login."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent
SMOKE = {
    "login": "test_login_and_platform_navigation_desktop_and_mobile",
    "personnel": "test_pending_personnel_branch_workflow",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="App name, dotted apps.* test label, or ui")
    parser.add_argument("--grep", choices=SMOKE, help="Select a single headless browser test")
    args = parser.parse_args()
    command = [sys.executable, str(ROOT / "manage.py"), "test", "--failfast"]
    if args.target == "ui":
        if not args.grep:
            parser.error("Choose --grep login or --grep personnel")
        label = "browser_tests.smoke.BrowserSmokeTests." + SMOKE[args.grep]
        env = dict(os.environ, DB_ENGINE="sqlite", BROWSER_HEADED="0", BROWSER_SLOW_MS="0")
        # Keep screenshots and failure traces outside the Django file watcher.
        work = Path(tempfile.mkdtemp(prefix="store-ui-"))
        result = subprocess.run([*command, label], cwd=work, env=env)
        if result.returncode:
            print(f"Browser diagnostics: {work / 'browser-test-artifacts'}", file=sys.stderr)
        else:
            shutil.rmtree(work)
        return result.returncode

    if args.grep:
        parser.error("--grep requires ui")
    target = args.target.removeprefix("apps.")
    if target == "apps" or not all(part.isidentifier() for part in target.split(".")):
        parser.error("Specify one app or dotted test label")
    if not (ROOT / "apps" / target.split(".")[0]).is_dir():
        parser.error("Unknown app")
    # Django reuses the test schema while still isolating test records.
    return subprocess.run([*command, f"apps.{target}", "--keepdb"], cwd=ROOT).returncode


if __name__ == "__main__":
    sys.exit(main())
