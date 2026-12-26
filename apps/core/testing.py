"""Shared helpers for tests."""
from django.contrib.auth import get_user_model
from django.core.management import call_command
import re

from django.conf import settings
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts import roles
from apps.accounts.services import apply_role

User = get_user_model()
PASSWORD = "S3cure-Pass!word"


class RoleTestCase(TestCase):
    """Seeds roles once per class and creates one user for every role."""

    password = PASSWORD

    @classmethod
    def make_user(cls, username, role, **extra):
        user = User.objects.create_user(
            username=username, email=f"{username}@example.com", password=PASSWORD, **extra
        )
        apply_role(user, role)
        return user

    @classmethod
    def setUpTestData(cls):
        call_command("seed_roles", verbosity=0)
        cls.superuser = cls.make_user("root_admin", roles.SUPER_ADMIN)
        cls.owner = cls.make_user("owner", roles.OWNER)
        cls.manager = cls.make_user("manager", roles.MANAGER)
        cls.cashier = cls.make_user("cashier", roles.CASHIER)
        cls.inventory = cls.make_user("inventory", roles.INVENTORY)
        cls.purchasing = cls.make_user("purchasing", roles.PURCHASING)
        cls.accountant = cls.make_user("accountant", roles.ACCOUNTANT)


class AuthenticatedERPClient(Client):
    """Authenticate business test clients through the real ERP login."""

    def sign_in(self, user, password=PASSWORD):
        if settings.APP_ENV != "test":
            raise ImproperlyConfigured(
                "AuthenticatedERPClient requires APP_ENV=test."
            )

        if settings.EMAIL_BACKEND != (
            "django.core.mail.backends.locmem.EmailBackend"
        ):
            raise ImproperlyConfigured(
                "AuthenticatedERPClient requires in-memory email."
            )

        if not getattr(
            settings, "OTP_LOGIN_INTEGRATION_ENABLED", False
        ):
            raise ImproperlyConfigured(
                "Centralized authentication must be enabled."
            )

        if settings.OTP_TEST_BYPASS:
            raise ImproperlyConfigured(
                "OTP bypass must be disabled for this test client."
            )

        self.logout()

        previous_messages = len(
            getattr(mail, "outbox", [])
        )

        response = self.post(
            reverse("accounts:login"),
            {
                "username": user.get_username(),
                "password": password,
            },
            REMOTE_ADDR="192.0.2.100",
        )

        if response.status_code != 302:
            raise AssertionError(
                "ERP password authentication failed."
            )

        if response.url == reverse("accounts:otp_verify"):
            messages = mail.outbox[previous_messages:]

            if not messages:
                raise AssertionError(
                    "OTP email was not generated."
                )

            message = messages[-1]

            if message.to != [user.email]:
                raise AssertionError(
                    "OTP email recipient mismatch."
                )

            match = re.search(
                r"\b[0-9]{6}\b",
                message.body,
            )

            if match is None:
                raise AssertionError(
                    "OTP verification code not found."
                )

            response = self.post(
                reverse("accounts:otp_verify"),
                {
                    "action": "verify",
                    "code": match.group(),
                },
                REMOTE_ADDR="192.0.2.100",
            )

            if response.status_code != 302:
                raise AssertionError(
                    "ERP OTP verification failed."
                )

        if self.session.get("_auth_user_id") != str(user.pk):
            raise AssertionError(
                "Authenticated ERP identity mismatch."
            )

        return response
