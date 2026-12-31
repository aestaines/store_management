from django.core.management.base import BaseCommand, CommandError

from apps.stores.drawer import profile_key
from apps.stores.models import Printer
from scripts.print_agent import main


class Command(BaseCommand):
    help = "Start the Windows print agent with cash-drawer support for one configured profile."

    def add_arguments(self, parser):
        parser.add_argument("--profile", required=True, type=int)
        parser.add_argument("--origin", default="http://127.0.0.1:8000")
        parser.add_argument("--printer", help="Exact installed Windows printer queue")

    def handle(self, *args, **options):
        profile = Printer.objects.filter(
            pk=options["profile"], is_active=True, purpose="receipt", drawer_pin__in=(2, 5),
            receipt_format__startswith="roll", terminal__is_active=True, store__is_active=True,
        ).select_related("terminal", "store").first()
        if not profile or profile.terminal.store_id != profile.store_id:
            raise CommandError("Check the active receipt profile, terminal assignment and drawer pin.")
        self.stdout.write(f"{profile.store.name} / {profile.terminal.name} / {profile.name} · Pin {profile.drawer_pin}")
        argv = ["--profile", str(profile.pk), "--origin", options["origin"]]
        if options["printer"]:
            argv.extend(["--printer", options["printer"]])
        main(argv, drawer_key=profile_key(profile.pk), drawer_pin=profile.drawer_pin)
