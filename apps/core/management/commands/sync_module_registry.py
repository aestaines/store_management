from django.core.management.base import BaseCommand, CommandError

from apps.core.registry import synchronize


class Command(BaseCommand):
    help = "Preview the deployment registry. Use --apply to persist changes."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        apply = options["apply"]
        try:
            changes = synchronize(dry_run=not apply)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        for operation, key in changes:
            self.stdout.write(f"{operation} {key}")
        mode = "Applied" if apply else "Preview"
        self.stdout.write(f"{mode} {len(changes)} change(s)")
