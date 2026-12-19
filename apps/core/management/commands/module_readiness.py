"""Read-only setup diagnostics for deployment operators."""
import json
from dataclasses import asdict

from django.core.management.base import BaseCommand

from apps.core.entitlements import module_status


class Command(BaseCommand):
    help = "Show tenant entitlement and setup for one module. Does not check user authorization."

    def add_arguments(self, parser):
        parser.add_argument("--business", type=int, required=True)
        parser.add_argument("--module", required=True)
        parser.add_argument("--branch", type=int)
        parser.add_argument("--operator", type=int)

    def handle(self, *args, **options):
        status = module_status(
            business_id=options["business"], key=options["module"],
            branch_id=options["branch"], operator_id=options["operator"],
        )
        self.stdout.write(json.dumps(dict(asdict(status), ready=status.ready), sort_keys=True))
