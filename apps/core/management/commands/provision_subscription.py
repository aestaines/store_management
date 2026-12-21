"""Operator-only, explicit initial enrollment. No implicit tenant updates."""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.audit_logs.services import Action, record
from apps.core.entitlements import deployment_catalog, required_modules
from apps.core.models import BusinessSubscription, RegisteredModule, SubscriptionPlan
from apps.stores.models import BusinessEntity


class Command(BaseCommand):
    help = "Preview initial business enrollment. Specify all modules including dependencies."

    def add_arguments(self, parser):
        parser.add_argument("--business", type=int, required=True)
        parser.add_argument("--plan", required=True)
        parser.add_argument("--revision", type=int, required=True)
        parser.add_argument("--module", action="extend", nargs="+", required=True)
        parser.add_argument("--compatibility", action="store_true")
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        code, version = options["plan"], options["revision"]
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,49}", code) or not 1 <= version <= 2147483647:
            raise CommandError("Use a lowercase plan slug and a positive revision.")
        businesses = BusinessEntity.objects.filter(is_active=True)
        if options["apply"]:
            businesses = businesses.select_for_update()
        business = businesses.filter(pk=options["business"]).first()
        if not business:
            raise CommandError("An active business is required.")
        keys = set(options["module"])
        if options["apply"]:
            list(RegisteredModule.objects.select_for_update().order_by("pk").values_list("pk", flat=True))
        catalog = deployment_catalog()
        for key in sorted(keys):
            required = required_modules(key, catalog)
            if not required:
                raise CommandError(f"Unavailable tenant module or dependency for {key}")
            if required - keys:
                raise CommandError(f"Explicitly include dependencies {sorted(required - keys)}")
        plans = SubscriptionPlan.objects.filter(code=code, version=version)
        if options["apply"]:
            plan, created = plans.select_for_update().get_or_create(code=code, version=version)
            if created:
                plan.modules.set(sorted(keys))
        else:
            plan = plans.first()
        if plan and (not plan.is_active or set(plan.modules.values_list("pk", flat=True)) != keys):
            raise CommandError("Inactive or conflicting plan revision. Choose a new version.")
        existing = BusinessSubscription.objects.filter(business=business).first()
        if existing:
            if existing.plan != plan or existing.compatibility != options["compatibility"]:
                raise CommandError("Existing subscription retained. Initial enrollment cannot replace it.")
            self.stdout.write("Already enrolled. No changes.")
            return
        details = dict(business_id=business.pk, plan=code, version=version,
                       modules=sorted(keys), compatibility=options["compatibility"])
        if not options["apply"]:
            self.stdout.write(f"Preview {details}")
            return
        subscription = BusinessSubscription.objects.create(
            business=business, plan=plan, starts_at=timezone.now(), compatibility=options["compatibility"],
        )
        record(Action.CONFIG, "core", username="provision_subscription", instance=subscription,
               new=details, message="Initial business subscription provisioned.")
        self.stdout.write(f"Enrolled {details}")
