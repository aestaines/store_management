from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.test import TestCase, RequestFactory
from apps.accounts import roles
from apps.accounts.forms import UserForm
from apps.accounts.views import _guard_target


class OwnerRoleGuardTests(TestCase):
    def test_non_superuser_cannot_select_or_manage_owner_role(self):
        User = get_user_model()
        actor = User.objects.create_user(username="actor", email="actor@example.com")
        owner = User.objects.create_user(username="owner", email="owner@example.com")
        group, _ = Group.objects.get_or_create(name=roles.OWNER)
        owner.groups.add(group)
        actor.groups.add(group)
        self.assertNotIn(roles.BUSINESS_OWNER, dict(UserForm(actor=actor).fields["role"].choices))
        request = RequestFactory().get("/")
        request.user = actor
        with self.assertRaises(PermissionDenied):
            _guard_target(request, owner)
        root = User.objects.create_superuser(username="root", email="root@example.com", password="test")
        self.assertIn(roles.BUSINESS_OWNER, dict(UserForm(actor=root).fields["role"].choices))
        request.user = root
        _guard_target(request, owner)
