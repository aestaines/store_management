from types import SimpleNamespace

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.sales.workspace_invoice import access_status
from apps.stores.business_workspace import branches
from apps.stores.models import BusinessEntity


class Command(BaseCommand):
    help = "Explain invoice series access for a login without changing permissions or settings."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("business", nargs="+", help="Business codes")

    def handle(self, username, business, **options):
        actor = get_user_model().objects.filter(username=username).first()
        if not actor:
            raise CommandError("Login not found.")
        for code in business:
            entity = BusinessEntity.objects.filter(code=code, is_active=True).first()
            if not entity or entity.primary_owner_id != actor.pk:
                self.stdout.write(f"{code} | No active business with this login as primary owner")
                continue
            allocation = "on" if entity.pk in settings.ERP_INVOICE_BUSINESS_IDS else "off"
            self.stdout.write(f"{code} | POS allocation {allocation}")
            available = branches(actor, entity.pk)
            if not available:
                self.stdout.write("No operational branch available for this owner")
            for branch in available:
                scope = SimpleNamespace(business_id=entity.pk, branch_id=branch.pk)
                visible, explanation = access_status(actor, scope)
                label = "visible" if visible else "hidden"
                self.stdout.write(f"{branch.name} ({branch.code}) | Invoice series {label} | {explanation}")
