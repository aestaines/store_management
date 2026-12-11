from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError

from apps.accounts import roles


class Command(BaseCommand):
    help = (
        "Create the 7 system roles with their default module permissions. Safe to run repeatedly: "
        "permissions of existing roles are left as customised unless --reset is given."
    )

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true",
                            help="Overwrite the permissions of existing roles with the defaults.")

    def handle(self, *args, **options):
        perms = {
            p.codename: p
            for p in Permission.objects.filter(content_type__app_label="accounts",
                                               codename__in=roles.ALL_CODENAMES)
        }
        missing = set(roles.ALL_CODENAMES) - set(perms)
        if missing:
            raise CommandError(
                f"Permissions not found: {sorted(missing)}. Run 'python manage.py migrate' first."
            )
        for name in roles.ROLE_NAMES:
            group, created = Group.objects.get_or_create(name=name)
            if created or options["reset"]:
                group.permissions.set([perms[c] for c in roles.ROLE_PERMISSIONS[name]])
                state = "created" if created else "reset"
            else:
                state = "kept"
            if options["verbosity"] > 0:
                self.stdout.write(f"{name}: {state}")
        if options["verbosity"] > 0:
            self.stdout.write(self.style.SUCCESS("Roles are ready."))
