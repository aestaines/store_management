from django.test import TestCase
from django.urls import reverse
from django.contrib.auth import get_user_model
from apps.accounts.business_access import create_business_entity, add_business_administrator


class AdministratorRemovalTests(TestCase):
    def test_removal_is_post_only_scoped_and_preserves_account(self):
        User = get_user_model()
        owner, delegate, outsider = [User.objects.create_user(username=n, email=n+"@example.com")
                                    for n in ("removeowner", "removedelegate", "removeoutsider")]
        entity = create_business_entity(owner=owner, code="REM", registered_name="Removal")
        foreign = create_business_entity(owner=outsider, code="REM2", registered_name="Foreign")
        member = add_business_administrator(actor=owner, business_entity=entity, user=delegate)
        url = reverse("stores:business_administrator_remove", args=[entity.pk, member.pk])
        self.client.force_login(delegate)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(outsider)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertEqual(self.client.post(reverse("stores:business_administrator_remove", args=[foreign.pk, member.pk])).status_code, 404)
        self.client.force_login(owner)
        self.assertEqual(self.client.get(url).status_code, 405)
        primary = entity.memberships.get(user=owner)
        self.assertEqual(self.client.post(reverse("stores:business_administrator_remove", args=[entity.pk, primary.pk])).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 302)
        member.refresh_from_db()
        delegate.refresh_from_db()
        self.assertFalse(member.is_active)
        self.assertTrue(delegate.is_active)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.force_login(delegate)
        self.assertEqual(self.client.get(reverse("stores:business_administrators", args=[entity.pk])).status_code, 404)
