"""Shared helpers for tests."""
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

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
