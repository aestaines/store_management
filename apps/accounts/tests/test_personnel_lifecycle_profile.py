from io import BytesIO
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from apps.accounts.business_access import create_business_entity
from apps.accounts.staff_onboarding import provision_staff_account
from apps.accounts.staff_branch_access import assign_staff_branch
from apps.accounts.personnel_assisted import issue_temporary_credential, complete_assisted_setup
from apps.accounts.personnel_lifecycle import deactivate_personnel, reopen_personnel
from apps.accounts.models import PersonnelPhoto, UserStoreAssignment, UserSession
from apps.stores.models import Store


class PersonnelLifecycleProfileTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.owner = U.objects.create_user(username="owner", email="owner@example.test")
        self.other = U.objects.create_user(username="other", email="other@example.test")
        self.entity = create_business_entity(owner=self.owner, code="LIFE", registered_name="Lifecycle")
        self.branch = Store.objects.create(name="Main", code="L1", business_entity=self.entity)
        self.member = provision_staff_account(actor=self.owner, business_entity=self.entity,
            username="worker", email="worker@example.test", role="Cashier", employee_id="E1")
        self.activate()

    def activate(self):
        assign_staff_branch(actor=self.owner, business_entity=self.entity,
            user=self.member.user, store=self.branch)
        secret = issue_temporary_credential(actor=self.owner, membership=self.member)
        self.user = complete_assisted_setup(membership=self.member, secret=secret,
            password="Permanent-example!42", confirmation="Permanent-example!42")
        self.member.refresh_from_db()

    def test_lifecycle_revokes_and_requires_new_activation(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)
        with self.assertRaises(PermissionDenied):
            deactivate_personnel(actor=self.other, membership=self.member)
        deactivate_personnel(actor=self.owner, membership=self.member)
        self.member.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual(self.member.lifecycle_status, "inactive")
        self.assertFalse(self.user.is_active)
        self.assertFalse(self.user.has_usable_password())
        self.assertIsNone(self.user.store_id)
        self.assertFalse(UserStoreAssignment.objects.filter(user=self.user, is_active=True).exists())
        self.assertFalse(UserSession.objects.filter(user=self.user).exists())
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 302)
        self.assertFalse(self.client.login(username=self.user.username, password="Permanent-example!42"))
        reopen_personnel(actor=self.owner, membership=self.member)
        self.member.refresh_from_db()
        self.assertEqual(self.member.lifecycle_status, "pending")
        self.assertFalse(self.member.user.is_active)
        self.activate()
        self.assertTrue(self.client.login(username=self.user.username, password="Permanent-example!42"))

    def test_self_photo_upload_read_remove(self):
        self.client.force_login(self.user)
        url = reverse("accounts:profile_photo")
        update = reverse("accounts:profile_photo_update")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(update).status_code, 405)
        stream = BytesIO()
        Image.new("RGB", (32, 32)).save(stream, format="PNG")
        self.client.post(update, {"action": "upload", "photo": SimpleUploadedFile("photo.png", stream.getvalue())})
        self.assertTrue(PersonnelPhoto.objects.filter(membership=self.member).exists())
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.client.post(update, {"action": "upload", "photo": SimpleUploadedFile("bad.png", b"invalid")})
        self.assertEqual(self.client.get(url).content, response.content)
        self.client.post(update, {"action": "remove"})
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(update, {"action": "remove"}).status_code, 302)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_non_personnel_photo(self):
        self.client.force_login(self.owner)
        stream = BytesIO()
        Image.new("RGB", (32, 32)).save(stream, format="PNG")
        update = reverse("accounts:profile_photo_update")
        url = reverse("accounts:profile_photo")
        self.client.post(update, {"action": "upload", "photo": SimpleUploadedFile("photo.png", stream.getvalue())})
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertContains(self.client.get(reverse("accounts:profile")), url)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(url).status_code, 404)


    def test_old_password_reset_link_invalid_after_deactivation(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        token = default_token_generator.make_token(self.user)
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        url = reverse("accounts:password_reset_confirm", args=[uid, token])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        confirm = response["Location"]
        deactivate_personnel(actor=self.owner, membership=self.member)
        response = self.client.post(confirm, {"new_password1": "Different-example!42",
                                             "new_password2": "Different-example!42"})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertFalse(self.user.has_usable_password())


    def test_status_modal_preserves_listing_query(self):
        self.client.force_login(self.owner)
        listing = reverse("accounts:personnel_list")
        url = reverse("accounts:personnel_lifecycle", args=[self.member.pk])
        query = "q=worker&status=active&per_page=25&page=1"
        response = self.client.get(listing + "?" + query)
        self.assertContains(response, 'data-bs-target="#status-%s"' % self.member.pk)
        self.assertContains(response, 'name="action" value="deactivate"')
        response = self.client.post(url + "?" + query, {"action": "deactivate"})
        self.assertRedirects(response, listing + "?" + query)
        self.member.refresh_from_db()
        self.assertEqual(self.member.lifecycle_status, "inactive")


    def test_reopening_resets_saved_overrides(self):
        from apps.accounts.staff_permissions import replace_staff_overrides
        replace_staff_overrides(actor=self.owner, business_entity=self.entity,
                                membership_id=self.member.pk, overrides={"view_sales": "deny"})
        deactivate_personnel(actor=self.owner, membership=self.member)
        self.assertTrue(self.member.permission_overrides.exists())
        reopen_personnel(actor=self.owner, membership=self.member)
        self.assertFalse(self.member.permission_overrides.exists())
        self.member.refresh_from_db()
        self.assertEqual(self.member.lifecycle_status, "pending")


    def test_secure_lifecycle_preserves_organization_history(self):
        from apps.organization.services import create_position, assign_position, set_supervisor
        from apps.organization.models import PersonnelPositionAssignment, ReportingRelationship
        def staff(suffix):
            return provision_staff_account(actor=self.owner, business_entity=self.entity,
                username="org"+suffix, email="org"+suffix+"@example.test", role="Cashier", employee_id="ORG-"+suffix)
        supervisor, subordinate = staff("1"), staff("2")
        position = create_position(actor=self.owner,business_entity=self.entity,code="clerk",title="Clerk")
        appointment = assign_position(actor=self.owner,business_entity=self.entity,membership_id=self.member.pk,position_id=position.pk)
        outgoing = set_supervisor(actor=self.owner,business_entity=self.entity,membership_id=self.member.pk,supervisor_id=supervisor.pk)
        incoming = set_supervisor(actor=self.owner,business_entity=self.entity,membership_id=subordinate.pk,supervisor_id=self.member.pk)
        retained = set_supervisor(actor=self.owner,business_entity=self.entity,membership_id=subordinate.pk,supervisor_id=supervisor.pk,is_primary=False)
        with self.assertRaises(PermissionDenied):
            deactivate_personnel(actor=self.other,membership=self.member)
        for link in (appointment,outgoing,incoming):
            link.refresh_from_db()
            self.assertIsNone(link.ended_at)
        deactivate_personnel(actor=self.owner,membership=self.member)
        for link in (appointment,outgoing,incoming):
            link.refresh_from_db()
            self.assertIsNotNone(link.ended_at)
        retained.refresh_from_db()
        self.assertIsNone(retained.ended_at)
        self.assertFalse(retained.is_primary)
        reopen_personnel(actor=self.owner,membership=self.member)
        self.activate()
        self.assertFalse(PersonnelPositionAssignment.objects.filter(membership=self.member,ended_at__isnull=True).exists())
        self.assertFalse(ReportingRelationship.objects.filter(membership=self.member,ended_at__isnull=True).exists())
        self.assertFalse(ReportingRelationship.objects.filter(supervisor=self.member,ended_at__isnull=True).exists())
        self.assertEqual(PersonnelPositionAssignment.objects.filter(membership=self.member).count(),1)
        new = assign_position(actor=self.owner,business_entity=self.entity,membership_id=self.member.pk,position_id=position.pk)
        self.assertNotEqual(new.pk,appointment.pk)


    def test_platform_generic_user_mutations_block_personnel(self):
        platform = get_user_model().objects.create_superuser(username="platformguard",email="platformguard@example.test",password="Platform-example!42")
        self.client.force_login(platform)
        for name in ("accounts:user_edit","accounts:user_toggle"):
            url = reverse(name,args=[self.user.pk])
            self.assertEqual(self.client.post(url,{"is_active":False}).status_code,403)
        self.assertEqual(self.client.get(reverse("accounts:user_edit",args=[self.user.pk])).status_code,403)
        change = reverse("admin:accounts_user_change",args=[self.user.pk])
        self.assertEqual(self.client.post(change,{"is_active":False}).status_code,403)
        self.assertEqual(self.client.post(reverse("admin:accounts_user_delete",args=[self.user.pk]),{"post":"yes"}).status_code,403)
        self.assertEqual(self.client.post(reverse("admin:auth_user_password_change",args=[self.user.pk]),{"password1":"Other-example!42","password2":"Other-example!42"}).status_code,403)
        self.user.refresh_from_db()
        self.member.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.member.lifecycle_status,"active")
        self.assertTrue(self.user.check_password("Permanent-example!42"))
