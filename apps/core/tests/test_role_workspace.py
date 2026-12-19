from io import StringIO

from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.business_access import create_business_entity
from apps.accounts.models import User
from apps.core.functional_roles import TEMPLATES, save_role
from apps.core.models import BranchRoleAssignment, BusinessRole, BusinessSubscription
from apps.core.registry import synchronize
from apps.organization.models import JobPosition


class RoleWorkspaceTests(TestCase):
    def setUp(self):
        synchronize(dry_run=False)
        self.owner = User.objects.create_user(username="owner", email="owner@example.test")
        self.other = User.objects.create_user(username="other", email="other@example.test")
        self.biz = create_business_entity(owner=self.owner, code="A", registered_name="Example Trading")
        self.foreign = create_business_entity(owner=self.other, code="B", registered_name="Other")
        self.job = JobPosition.objects.create(business_entity=self.biz, code="C01", title="Counter staff")
        call_command("provision_subscription", business=self.biz.pk, plan="demo", revision=1,
                     module=["aes.retail.catalog", "aes.retail.inventory", "aes.retail.sales",
                             "aes.retail.pos"], apply=True, stdout=StringIO())
        self.url = reverse("core:roles", args=[self.biz.pk])
        self.recommend = reverse("core:role_recommend", args=[self.biz.pk, self.job.pk])
        self.client.force_login(self.owner)

    def test_template_create_and_edit(self):
        page = self.client.get(self.url, {"template": "cashier"})
        self.assertContains(page, "Capability matrix")
        self.assertEqual(page.context["selected"], TEMPLATES["cashier"])
        response = self.client.post(self.url, {
            "name": "Counter", "actions": TEMPLATES["cashier"], "revision": page.context["revision"],
        })
        role = BusinessRole.objects.get()
        edit = reverse("core:role_edit", args=[self.biz.pk, role.pk])
        self.assertRedirects(response, edit)
        self.client.post(edit, {"name": "Front desk", "actions": ["aes.retail.pos.open"],
                                "revision": self.client.get(edit).context["revision"]})
        role.refresh_from_db()
        self.assertEqual(role.name, "Front desk")
        self.assertEqual(role.actions, ["aes.retail.pos.open"])

    def test_position_suggestions_do_not_grant_roles_and_can_be_cleared(self):
        role = save_role(actor=self.owner, business_id=self.biz.pk, name="Cashier", actions=TEMPLATES["cashier"])
        for values in ([role.pk], []):
            page = self.client.get(self.recommend)
            self.assertContains(page, "Counter staff")
            response = self.client.post(self.recommend, {"roles": values, "revision": page.context["revision"]})
            self.assertRedirects(response, self.recommend)
            self.assertEqual(list(self.job.recommended_roles.values_list("pk", flat=True)), values)
            self.assertFalse(BranchRoleAssignment.objects.exists())

    def test_non_owner_denied_and_foreign_position_hidden(self):
        foreign = JobPosition.objects.create(business_entity=self.foreign, code="C02", title="Other")
        self.assertEqual(self.client.get(reverse("core:role_recommend", args=[self.biz.pk, foreign.pk])).status_code, 404)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.recommend, {}).status_code, 403)

    def test_server_rejects_unavailable_and_unreviewed_actions(self):
        BusinessSubscription.objects.get().suspended_modules.add("aes.retail.pos")
        page = self.client.get(self.url)
        self.assertNotIn("aes.retail.pos.open", page.context["available"])
        for code in ("aes.retail.pos.open", "aes.platform.users.manage"):
            response = self.client.post(self.url, {"name": "Counter", "actions": [code],
                                                   "revision": page.context["revision"]})
            self.assertContains(response, "Choose distinct reviewed actions")
            self.assertFalse(BusinessRole.objects.exists())

    def test_stale_form_cannot_overwrite_another_session(self):
        role = save_role(actor=self.owner, business_id=self.biz.pk, name="Counter", actions=TEMPLATES["cashier"])
        edit = reverse("core:role_edit", args=[self.biz.pk, role.pk])
        revision = self.client.get(edit).context["revision"]
        save_role(actor=self.owner, business_id=self.biz.pk, role_id=role.pk,
                  name="New name", actions=TEMPLATES["stock_viewer"])
        response = self.client.post(edit, {"name": "Old", "actions": TEMPLATES["cashier"], "revision": revision})
        self.assertEqual(response.status_code, 409)
        role.refresh_from_db()
        self.assertEqual(role.name, "New name")

    def test_no_subscription_and_csrf(self):
        BusinessSubscription.objects.update(is_active=False)
        self.assertContains(self.client.get(self.url), "No reviewed actions")
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        self.assertEqual(client.post(self.url, {}).status_code, 403)
