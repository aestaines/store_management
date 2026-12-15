from django.core.management.base import BaseCommand

from apps.stores.regulatory_services import expire_regulatory_approvals


class Command(BaseCommand):
    help = "Deactivate expired regulatory approvals and suspend their active invoice series."

    def handle(self, *args, **options):
        result = expire_regulatory_approvals()
        self.stdout.write(
            self.style.SUCCESS(
                "Expiry processing completed: "
                f"{result['approvals_deactivated']} approval(s) deactivated; "
                f"{result['invoice_series_suspended']} invoice series suspended."
            )
        )
