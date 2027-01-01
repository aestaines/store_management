"""Suspend or resume a plan module for one business without changing shared plans."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.audit_logs.services import Action, record
from apps.core.models import BusinessSubscription
from django.core.exceptions import PermissionDenied
from apps.core.transaction_security import lock_business_for_operation


class Command(BaseCommand):
    help = "Preview a business module suspension or resumption. Use --apply to persist."

    def add_arguments(self, parser):
        parser.add_argument("--business", type=int, required=True)
        parser.add_argument("--module", required=True)
        parser.add_argument("--operation", choices=("suspend", "resume"), required=True)
        parser.add_argument("--reason", required=True)
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        key = options["module"]
        reason = options["reason"].strip()
        if not reason or len(reason) > 250:
            raise CommandError("Provide a reason of up to 250 characters.")
        rows = BusinessSubscription.objects.filter(business_id=options["business"])
        if options["apply"]:
            try:
                lock_business_for_operation(options["business"])
            except PermissionDenied as exc:
                raise CommandError(
                    "An active business is required."
                ) from exc
            rows = rows.select_for_update()
        sub = rows.first()
        if not sub or key not in set(sub.plan.modules.values_list("pk", flat=True)):
            raise CommandError("An existing subscription with this module is required.")
        if key == "aes.platform.help" and options["operation"] == "suspend":
            raise CommandError("Help is protected.")
        previous = sub.suspended_modules.filter(pk=key).exists()
        suspended = options["operation"] == "suspend"
        if previous == suspended:
            self.stdout.write("No changes.")
            return
        details = dict(business_id=sub.business_id, module=key, suspended=suspended)
        if not options["apply"]:
            self.stdout.write(f"Preview {details}")
            return
        if suspended:
            sub.suspended_modules.add(key)
        else:
            sub.suspended_modules.remove(key)
        record(Action.CONFIG, "core", username="set_module_availability", instance=sub,
               old={"suspended": previous}, new=details, message=reason)
        self.stdout.write(f"Applied {details}")
