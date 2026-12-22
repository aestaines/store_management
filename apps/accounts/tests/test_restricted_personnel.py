from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import BusinessEntityStaffMembership, UserStoreAssignment
from apps.stores.models import BusinessEntity, Store


class RestrictedPersonnelTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user(username="owner", email="owner@example.test")
        self.user = U.objects.create_user(username="worker", email="worker@example.test", password="Strong-example!42")
        self.entity = BusinessEntity.objects.create(code="A", registered_name="A")
        self.member = BusinessEntityStaffMembership.objects.create(
            business_entity=self.entity, user=self.user, created_by=self.owner,
            role="Cashier", employee_id="E1", restricted_login=True,
            lifecycle_status="active", is_active=True,
        )
        self.branch = Store.objects.create(name="Main", code="A1", business_entity=self.entity)
        UserStoreAssignment.objects.create(user=self.user, store=self.branch)
        self.user.store = self.branch
        self.user.save(update_fields=["store"])
        self.client.force_login(self.user)

    def test_account_page_allowed_and_operations_denied(self):
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)
        for path in ("/dashboard/", reverse("catalog:product_list"), "/sales/", "/inventory/", "/admin/",
                     reverse("accounts:personnel_list"), reverse("accounts:user_list")):
            self.assertEqual(self.client.get(path).status_code, 403, path)
        self.assertEqual(self.client.post(reverse("accounts:personnel_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("catalog:api_variant_search")).status_code, 403)
        self.assertEqual(self.client.post(reverse("sales:api_checkout")).status_code, 403)
        self.assertEqual(self.client.get("/catalog/").status_code, 404)

    def test_inactive_membership_denies_account_page(self):
        self.member.is_active = False
        self.member.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 403)


    def test_removed_branch_denies_access_but_allows_logout(self):
        UserStoreAssignment.objects.filter(user=self.user).update(is_active=False)
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 403)
        self.assertIn(self.client.post(reverse("accounts:logout")).status_code, (200, 302))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_conflicting_global_role_denies_access(self):
        from django.contrib.auth.models import Group
        self.user.groups.add(Group.objects.create(name="Unexpected role"))
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 403)

    def test_accidentally_enabled_pending_account_is_denied(self):
        self.member.lifecycle_status = "pending"
        self.member.restricted_login = False
        self.member.is_active = False
        self.member.save(update_fields=["lifecycle_status", "restricted_login", "is_active"])
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 403)


    def test_login_ignores_operational_next_for_restricted_user(self):
        self.client.logout()
        response = self.client.post(reverse("accounts:login") + "?next=/sales/", {
            "username": self.user.username, "password": "Strong-example!42", "next": "/sales/",
        })
        self.assertRedirects(response, reverse("accounts:profile"))

    def test_inactive_administrator_history_does_not_block_personnel(self):
        from apps.accounts.models import BusinessEntityMembership
        membership = BusinessEntityMembership.objects.create(
            business_entity=self.entity, user=self.user,
            role="administrator", is_active=False,
        )
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)
        self.assertEqual(self.client.get("/organization/").status_code, 403)
        membership.is_active = True
        membership.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 403)
        membership.is_active = False
        membership.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)

    def test_remove_inactive_administrator_preserves_personnel(self):
        from apps.accounts.business_access import remove_business_administrator
        from apps.accounts.models import BusinessEntityMembership
        from django.core.exceptions import PermissionDenied, ValidationError
        platform = get_user_model().objects.create_superuser(
            username="platform", email="platform@example.test", password="Strong-example!42")
        membership = BusinessEntityMembership.objects.create(
            business_entity=self.entity, user=self.user,
            role="administrator", is_active=True,
        )
        with self.assertRaises(PermissionDenied):
            remove_business_administrator(actor=self.user, business_entity=self.entity, user=self.user)
        with self.assertRaises(ValidationError):
            remove_business_administrator(actor=platform, business_entity=self.entity, user=self.user)
        membership.is_active = False
        membership.save(update_fields=["is_active"])
        remove_business_administrator(actor=platform, business_entity=self.entity, user=self.user)
        self.assertFalse(BusinessEntityMembership.objects.filter(pk=membership.pk).exists())
        self.user.refresh_from_db()
        self.member.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertTrue(self.member.is_active)
        self.assertTrue(UserStoreAssignment.objects.filter(user=self.user, store=self.branch, is_active=True).exists())
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)

    def test_sidebar_uses_effective_operational_route_permissions(self):
        from unittest.mock import patch
        from apps.core.navigation import build_navigation
        with patch("apps.core.module_navigation.arrange", side_effect=lambda links: links):
            def urls(codes):
                return {link["href"] for link in build_navigation(
                    self.user, "", capabilities=codes) if link["type"] == "link"}
            basic = urls({"use_pos"})
            self.assertIn(reverse("sales:pos"), basic)
            self.assertNotIn(reverse("sales:hold_list"), basic)
            self.assertNotIn(reverse("dashboard:index"), basic)
            self.assertNotIn(reverse("catalog:product_list"), basic)
            expanded = urls({"use_pos", "resume_sale", "view_dashboard"})
            self.assertIn(reverse("sales:hold_list"), expanded)
            self.assertIn(reverse("dashboard:index"), expanded)
            self.assertNotIn(reverse("organization:index"), expanded)

    def test_portrait_survives_inactive_administrator_history(self):
        from io import BytesIO
        from PIL import Image
        from apps.accounts.models import BusinessEntityMembership, PersonnelPhoto
        buf = BytesIO()
        Image.new("RGB", (32, 32)).save(buf, "JPEG")
        portrait = buf.getvalue()
        PersonnelPhoto.objects.create(membership=self.member, content=portrait)
        admin = BusinessEntityMembership.objects.create(
            business_entity=self.entity, user=self.user,
            role="administrator", is_active=False,
        )
        url = reverse("accounts:profile_photo")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, portrait)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        page = self.client.get(reverse("accounts:profile"))
        self.assertContains(page, f'src="{url}" width="32" height="32"')
        admin.is_active = True
        admin.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(url).status_code, 403)
        admin.is_active = False
        admin.save(update_fields=["is_active"])
        admin.delete()
        self.assertEqual(self.client.get(url).content, portrait)
        self.assertTrue(PersonnelPhoto.objects.filter(membership=self.member).exists())

    def test_scoped_personnel_audit_is_read_only(self):
        from io import StringIO
        from django.core.management import call_command
        from apps.accounts.models import BusinessEntityMembership
        admin = BusinessEntityMembership.objects.create(
            business_entity=self.entity, user=self.user,
            role="administrator", is_active=True,
        )
        output = StringIO()
        call_command("audit_personnel_access", user_id=self.user.pk,
                     business_id=self.entity.pk, stdout=output)
        self.assertIn("conflicting active administrator membership", output.getvalue())
        self.assertIn("No records changed.", output.getvalue())
        admin.refresh_from_db()
        self.assertTrue(admin.is_active)
        output = StringIO()
        call_command("audit_personnel_access", user_id=self.owner.pk, stdout=output)
        self.assertIn("Findings: 0.", output.getvalue())

    def test_reconcile_inactive_admin_grants(self):
        from io import StringIO
        from django.core.management import call_command
        from apps.accounts.models import BusinessEntityMembership, BusinessPermissionGrant, User
        actor = User.objects.create_superuser(username="reconcile-platform", password="test-password")
        admin = BusinessEntityMembership.objects.create(
            business_entity=self.entity, user=self.user,
            role="administrator", is_active=False,
        )
        grant = BusinessPermissionGrant.objects.create(membership=admin, code="legacy.test")
        args = dict(business_id=self.entity.pk, actor_id=actor.pk, user_id=self.user.pk)
        output = StringIO()
        call_command("reconcile_inactive_admin_grants", stdout=output, **args)
        self.assertIn("Preview: 1 grant(s).", output.getvalue())
        self.assertTrue(BusinessPermissionGrant.objects.filter(pk=grant.pk).exists())
        call_command("reconcile_inactive_admin_grants", apply=True, stdout=StringIO(), **args)
        self.assertFalse(BusinessPermissionGrant.objects.filter(pk=grant.pk).exists())
        self.assertTrue(BusinessEntityMembership.objects.filter(pk=admin.pk, is_active=False).exists())
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        output = StringIO()
        call_command("reconcile_inactive_admin_grants", apply=True, stdout=output, **args)
        self.assertIn("Revoked: 0 grant(s).", output.getvalue())
