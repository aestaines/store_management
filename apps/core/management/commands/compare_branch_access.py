import json
from dataclasses import asdict

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User
from apps.core.access_comparison import compare_access
from apps.core.functional_roles import REVIEWED


class Command(BaseCommand):
    help = "Compare legacy personnel checks with proposed branch roles. No live grants."

    def add_arguments(self, parser):
        for name in ("business", "branch", "operator"):
            parser.add_argument("--" + name, required=True, type=int)
        parser.add_argument("--action", choices=sorted(REVIEWED))

    def handle(self, *, business, branch, operator, action, **options):
        if any(type(pk) is not int or not 0 < pk < 2**63 for pk in (business, branch, operator)):
            raise CommandError("Use positive integer IDs.")
        rows = []
        for key in [action] if action else sorted(REVIEWED):
            try:
                item = compare_access(operator_id=operator, business_id=business, branch_id=branch, action=key)
            except User.DoesNotExist:
                raise CommandError("Unknown operator.") from None
            except ValueError as error:
                raise CommandError(str(error)) from error
            rows.append(dict(asdict(item), legacy_candidate=item.legacy_candidate,
                             differs=item.legacy_candidate != item.proposed))
        self.stdout.write(json.dumps(rows, indent=2))
