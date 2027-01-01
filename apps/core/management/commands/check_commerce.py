"""Read-only support diagnostic for a selected business and branch."""
from django.core.management.base import BaseCommand, CommandError

from apps.core import store_commerce
from apps.stores.models import BusinessEntity, Store


class Command(BaseCommand):
    help = "Explain E-commerce seller access for the primary owner of one business/branch (read-only)."

    def add_arguments(self, parser):
        parser.add_argument("--business", required=True, help="Business code")
        parser.add_argument("--branch", required=True, help="Store code within the business")

    def handle(self, *args, **options):
        business = BusinessEntity.objects.filter(code=options["business"]).first()
        if business is None:
            raise CommandError("Business code not found.")
        branch = Store.objects.filter(business_entity=business, code=options["branch"]).first()
        if branch is None:
            raise CommandError("Branch code not found in this business.")
        self.stdout.write(f"Business: {business.code} · Branch: {branch.code}")
        issue = store_commerce.owner_setup_issue(business, branch)
        if issue:
            self.stdout.write(self.style.WARNING(f"Setup required: {issue}"))
        else:
            self.stdout.write(self.style.SUCCESS(
                "Ready: sign in as the primary owner, select this business and branch, "
                "and open All Applications > E-commerce > Online order requests."
            ))
        self.stdout.write("No records changed.")
