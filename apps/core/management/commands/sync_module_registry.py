from dataclasses import asdict
import json

from django.core.exceptions import ValidationError
from django.db import transaction
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from apps.core.module_manifests import SETUP
from apps.core.registry import grouped_deployment_manifest, synchronize


class Command(BaseCommand):
    help = "Preview the deployment registry. Use --apply to persist changes."

    def add_arguments(self, parser):
        parser.add_argument("--menus", action="store_true", help="Include navigation groups and pages.")
        parser.add_argument("--pages", action="store_true", help="Include functional page metadata.")
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--manifest", action="store_true", help="Print validated code definitions as JSON.")
        mode.add_argument("--applications", action="store_true", help="Print validated applications, suites and industries as JSON.")
        mode.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        apply = options["apply"]
        try:
            if options["manifest"] or options["applications"]:
                if options["menus"] or options["pages"]:
                    flag = "--applications" if options["applications"] else "--manifest"
                    raise CommandError(f"--menus and --pages cannot be combined with {flag}.")
                modules, applications, groups = grouped_deployment_manifest()
                if options["applications"]:
                    payload = {"applications": [asdict(app) for app in applications.values()], **groups}
                else:
                    payload = {"modules": modules, "setup": SETUP}
                self.stdout.write(json.dumps(payload, sort_keys=True, indent=2))
                return
            with transaction.atomic():
                changes = synchronize(dry_run=not apply)
                if options["menus"]:
                    from apps.core.menu_registry import sync_menus
                    additions, extras, reassignments = sync_menus(dry_run=not apply)
                if options["pages"]:
                    if not apply:
                        call_command("sync_page_registry", prospective_modules=True, stdout=self.stdout)
                    else:
                        call_command("sync_page_registry", apply=True, stdout=self.stdout)
        except (ValueError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc
        for operation, key in changes:
            self.stdout.write(f"{operation} {key}")
        mode = "Applied" if apply else "Preview"
        self.stdout.write(f"{mode} {len(changes)} change(s)")
        if options["menus"]:
            for code in additions:
                self.stdout.write(f"create menu {code}")
            for code, previous, target in reassignments:
                self.stdout.write(f"reassign menu {code}: {previous} -> {target}")
            for code in extras:
                self.stdout.write(f"Unmanaged menu retained: {code}")
            self.stdout.write(f"{mode} {len(additions)} menu addition(s)")
            self.stdout.write(f"{mode} {len(reassignments)} menu reassignment(s)")
