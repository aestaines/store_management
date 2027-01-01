"""Local pilot provisioning; public verified registration is a separate milestone."""
from getpass import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, connection, transaction

from apps.audit_logs import services as audit
from apps.customers.models import CustomerPortalProfile
from apps.customers.portal_policy import enabled


class Command(BaseCommand):
    help = "Create an isolated customer-only login in local development (interactive password)."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--email", required=True)
        parser.add_argument("--name", default="")

    def handle(self, *args, **options):
        if not enabled() or str(connection.settings_dict.get("HOST") or "").lower() not in {"", "localhost", "127.0.0.1", "::1"}:
            raise CommandError("Customer provisioning requires an enabled local development/test portal.")
        username, email, name = options["username"].strip(), options["email"].strip().lower(), options["name"].strip()
        User = get_user_model()
        if not username or len(username) > 150 or len(email) > 254 or len(name) > 150:
            raise CommandError("Invalid username, email or name length.")
        try:
            UnicodeUsernameValidator()(username)
            validate_email(email)
        except ValidationError as exc:
            raise CommandError(exc.messages[0]) from exc
        if User.objects.filter(username__iexact=username).exists() or User.objects.filter(email__iexact=email).exists():
            raise CommandError("An account already exists. Sign in with the existing account; no account was changed.")
        user = User(username=username, email=email, first_name=name)
        password = getpass("New customer password: ")
        if not password or password != getpass("Confirm customer password: "):
            raise CommandError("Passwords do not match.")
        try:
            validate_password(password, user)
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from exc
        try:
            with transaction.atomic():
                user.set_password(password)
                user.save()
                CustomerPortalProfile.objects.create(user=user, portal_only=True)
                audit.record(audit.Action.CREATE, "customers", username="local_customer_setup",
                             instance=user, message="Local customer-only account provisioned")
        except IntegrityError as exc:
            raise CommandError("Account already exists or could not be created. No account was changed.") from exc
        self.stdout.write(self.style.SUCCESS(f"Created customer-only login: {username}. No business or personnel grants assigned."))
