from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User
from apps.core.functional_roles import TEMPLATES, save_role
from apps.core.models import BranchRoleAssignment, BusinessRole, BusinessSubscription
from apps.core.registry import synchronize
from apps.organization.models import JobPosition


class PlannerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        synchronize(dry_run=False)
        cls.owner = User.objects.create_user(username="owner", email="owner@example.test")
        cls.business = create_business_entity(owner=cls.owner, code="A", registered_name="Harbor Market")
        cls.other = create_business_entity(owner=cls.owner, code="B", registered_name="Another store")
        cls.position = JobPosition.objects.create(business_entity=cls.business, code="CS", title="Cashier")
        cls.url = reverse("organization:position_roles", args=[cls.business.pk, cls.position.pk])
        call_command("provision_subscription", business=cls.business.pk, plan="retail", revision=1,
                     module=["aes.retail.catalog", "aes.retail.inventory", "aes.retail.sales", "aes.retail.pos"],
                     apply=True, stdout=StringIO())

    def setUp(self):
        self.client.force_login(self.owner)

    def create_data(self):
        response = self.client.get(self.url, {"template": "cashier"})
        self.assertEqual(response.context["name"], "Cashier")
        return {"revision": response.context["revision"], "name": "Front counter",
                "operation": "create", "actions": TEMPLATES["cashier"][:2]}

    def test_create_reuse_and_remove_without_live_grants(self):
        overview = reverse("organization:overview", args=[self.business.pk])
        pages = reverse("organization:position_pages", args=[self.business.pk, self.position.pk])
        actions = reverse("organization:position_capabilities", args=[self.business.pk, self.position.pk])
        response = self.client.get(overview, {"tab": "positions"})
        self.assertContains(response, f'href="{pages}"', count=1)
        self.assertContains(response, "Position permissions")
        self.assertNotContains(response, f'href="{self.url}"')

        # Legacy planning remains reachable through the unified permission editor.
        response = self.client.get(pages)
        self.assertContains(response, f'href="{actions}"')
        self.assertContains(response, f'href="{self.url}"')
        self.assertContains(response, "Legacy access (older modules)")
        data = self.create_data()
        self.assertRedirects(self.client.post(self.url, data), self.url)
        role = self.position.recommended_roles.get()
        self.assertEqual(set(role.actions), set(data["actions"]))
        self.assertEqual(role.business, self.business)
        self.assertContains(self.client.post(self.url, data), "role plan changed")
        update = {"operation": "update", "revision": self.client.get(self.url).context["revision"]}
        self.assertContains(self.client.post(self.url, update), "Confirm removal of unchecked recommendations")
        self.assertRedirects(self.client.post(self.url, dict(update, confirm_removal="yes")), self.url)
        self.assertFalse(self.position.recommended_roles.exists())
        update["revision"] = self.client.get(self.url).context["revision"]
        self.assertRedirects(self.client.post(self.url, dict(update, roles=[role.pk])), self.url)
        self.assertEqual(self.position.recommended_roles.get(), role)
        self.assertFalse(BranchRoleAssignment.objects.exists())

    def test_foreign_position_role_and_non_owner_denied(self):
        foreign = BusinessRole.objects.create(business=self.other, name="Secret", actions=TEMPLATES["cashier"])
        response = self.client.get(self.url)
        self.assertNotContains(response, "Secret")
        result = self.client.post(self.url, {"operation": "update", "revision": response.context["revision"],
                                             "roles": [foreign.pk]})
        self.assertContains(result, "eligible roles from this business")
        self.assertFalse(self.position.recommended_roles.exists())
        wrong = reverse("organization:position_roles", args=[self.other.pk, self.position.pk])
        self.assertEqual(self.client.get(wrong).status_code, 404)
        for superuser in (False, True):
            actor = User.objects.create_user(username=str(superuser), email=f"{superuser}@example.test",
                                             is_superuser=superuser)
            self.client.force_login(actor)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.post(self.url, {}).status_code, 403)

    def test_unenrolled_business_explains_setup_and_displays_examples(self):
        position = JobPosition.objects.create(business_entity=self.other, code="CS", title="Counter")
        response = self.client.get(reverse("organization:position_roles", args=[self.other.pk, position.pk]))
        self.assertContains(response, "This business has no module subscription")
        self.assertContains(response, "Hold a sale")
        self.assertNotContains(response, 'name="operation"')

    def test_subscription_changes_and_invalid_actions_fail_closed(self):
        data = self.create_data()
        self.assertContains(self.client.post(self.url, dict(data, actions=["aes.retail.pos.refund"])),
                            "distinct reviewed actions")
        BusinessSubscription.objects.filter(business=self.business).update(is_active=False)
        self.assertContains(self.client.get(self.url), "No actions are available")
        self.assertContains(self.client.post(self.url, data), "role plan changed")
        self.assertFalse(BusinessRole.objects.exists())

    def test_unavailable_recommendation_rolls_back_new_role(self):
        old = save_role(actor=self.owner, business_id=self.business.pk, name="Legacy", actions=TEMPLATES["cashier"])
        self.position.recommended_roles.add(old)
        old.actions = ["unavailable"]
        old.save()
        self.assertContains(self.client.post(self.url, self.create_data()), "eligible roles from this business")
        self.assertEqual(BusinessRole.objects.count(), 1)
        self.assertEqual(self.position.recommended_roles.get(), old)


    def test_cashier_preset_groups_only_reviewed_actions(self):
        response = self.client.get(self.url, {"template": "cashier"})
        self.assertContains(response, 'role="switch"', count=6)
        rows = response.context["sections"]["Point of sale (POS)"]
        self.assertCountEqual([key for key, _, selected, _ in rows if selected], TEMPLATES["cashier"])
        self.assertNotContains(response, "aes.retail.pos.refund")
