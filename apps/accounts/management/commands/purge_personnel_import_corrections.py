from django.core.management.base import BaseCommand
from django.utils import timezone
from apps.accounts.models import PersonnelImportHistory


class Command(BaseCommand):
    help = "Remove expired rejected personnel data while retaining import receipt metadata."

    def handle(self, *args, **options):
        count = PersonnelImportHistory.objects.filter(correction_expires_at__lte=timezone.now()).exclude(rejected_rows=[]).update(rejected_rows=[])
        self.stdout.write(f"Purged correction data from {count} import receipts.")
