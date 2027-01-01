from collections import Counter

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.core.models import PlanChangeRequest
from apps.core.plan_changes import apply_due


class Command(BaseCommand):
    help = "Preview due plan changes. Use --apply to process expired terms without extending access."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        due = PlanChangeRequest.objects.filter(
            status="scheduled", subscription__ends_at__lte=timezone.now(),
            subscription__business__is_active=True,
        ).order_by("pk").values_list("pk", "subscription__business_id")
        counts = Counter()
        for pk, business in due:
            result = apply_due(pk, business) if options["apply"] else "due"
            self.stdout.write(f"Request #{pk} · business #{business} · {result}")
            counts[result] += 1
        self.stdout.write(f"{sum(counts.values())} due requests.")
        if counts["blocked"]:
            raise CommandError("Some requests require review in Plan changes → Scheduled.")
