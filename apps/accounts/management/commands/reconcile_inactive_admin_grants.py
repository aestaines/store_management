from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from apps.accounts.models import BusinessEntityMembership, User
from apps.accounts.business_access import _clear_delegated_grants
from apps.stores.models import BusinessEntity


class Command(BaseCommand):
    help = "Preview or revoke residual grants on inactive administrator memberships."

    def add_arguments(self, parser):
        parser.add_argument("--business-id", type=int, required=True)
        parser.add_argument("--actor-id", type=int, required=True)
        parser.add_argument("--user-id", type=int)
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        entity = BusinessEntity.objects.select_for_update().filter(
            pk=options["business_id"], is_active=True).first()
        actor = User.objects.select_for_update().filter(
            pk=options["actor_id"], is_active=True, is_superuser=True).first()
        if not entity or not actor:
            raise CommandError("An active business and platform superuser are required.")
        members = BusinessEntityMembership.objects.select_for_update().filter(
            business_entity=entity, role="administrator", is_active=False,
        ).exclude(user_id=entity.primary_owner_id)
        if options["user_id"] is not None:
            members = members.filter(user_id=options["user_id"])
        count = 0
        for member in members.order_by("pk"):
            codes = list(member.permission_grants.values_list("code", flat=True))
            if not codes:
                continue
            count += len(codes)
            self.stdout.write(f"Membership {member.pk}: {len(codes)} obsolete grant(s)")
            if options["apply"]:
                _clear_delegated_grants(actor=actor, membership=member,
                    reason="Reconciled residual grants on inactive administrator.")
        self.stdout.write(f"{'Revoked' if options['apply'] else 'Preview'}: {count} grant(s).")
