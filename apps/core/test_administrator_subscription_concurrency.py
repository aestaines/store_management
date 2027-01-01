from unittest.mock import patch

from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.exceptions import ValidationError
from django.test import RequestFactory, skipUnlessDBFeature
from django.template.response import TemplateResponse

from apps.accounts.models import User
from apps.core import subscriptions
from apps.core import test_administrator_capability_concurrency as fixtures
from apps.core.administrator_capability_access import (
    editable_administrator_capabilities,
)


@skipUnlessDBFeature("has_select_for_update")
class AdministratorSubscriptionConcurrencyTests(
    fixtures.AdministratorCapabilityConcurrencyTests
):

    def subscription_request(self, data):
        request = RequestFactory().post(
            "/subscriptions/manage/",
            data=data,
        )

        request.user = User.objects.get(
            pk=self.platform.pk,
        )

        request.session = {}
        request._messages = FallbackStorage(request)

        return request

    def review_subscription(self, state, suspended=()):
        data = {
            "plan": str(self.plan.pk),
            "state": state,
            "ends_at": "",
            "suspended": list(suspended),
            "reason": "Concurrent subscription security test.",
        }

        request = self.subscription_request(data)

        with patch(
            "apps.core.subscriptions.render",
            side_effect=lambda request, template, context:
                TemplateResponse(request, template, context),
        ):
            response = subscriptions.manage(
                request,
                self.business.pk,
            )

        self.assertEqual(response.status_code, 200)

        context = response.context_data

        self.assertTrue(
            context.get("token"),
            f"Subscription review failed: {context}",
        )

        data["confirm"] = context["token"]

        return data

    def confirm_subscription(self, data):
        request = self.subscription_request(data)

        response = subscriptions.manage(
            request,
            self.business.pk,
        )

        self.assertEqual(
            response.status_code,
            302,
            "Confirmed subscription change must redirect.",
        )

    def resolve_runtime(self):
        from apps.core import (
            test_administrator_capability_subscription,
        )

        return (
            test_administrator_capability_subscription
            .AdministratorCapabilitySubscriptionTests
            .resolve_runtime(self)
        )

    def test_subscription_pause_and_grant_assignment(self):
        proposal = self.review_subscription("paused")

        results = self.compete(
            lambda actor: self.replace(
                actor,
                {self.capability.pk},
                set(),
            ),
            lambda actor: self.confirm_subscription(proposal),
        )

        self.assertEqual(results[1], "saved")

        self.assertIn(
            results[0],
            {"saved", "denied"},
        )

        self.subscription.refresh_from_db()

        self.assertFalse(self.subscription.is_active)

        expected = (
            {self.capability.pk}
            if results[0] == "saved"
            else set()
        )

        self.assertEqual(self.selected(), expected)

        self.assertFalse(self.resolve_runtime().granted)

    def test_module_suspension_and_grant_assignment(self):
        proposal = self.review_subscription(
            "active",
            suspended=[self.MODULE],
        )

        results = self.compete(
            lambda actor: self.replace(
                actor,
                {self.capability.pk},
                set(),
            ),
            lambda actor: self.confirm_subscription(proposal),
        )

        self.assertEqual(results[1], "saved")

        self.assertIn(
            results[0],
            {"saved", "denied"},
        )

        self.assertTrue(
            self.subscription.suspended_modules.filter(
                pk=self.MODULE,
            ).exists()
        )

        expected = (
            {self.capability.pk}
            if results[0] == "saved"
            else set()
        )

        self.assertEqual(self.selected(), expected)

        self.assertFalse(self.resolve_runtime().granted)

    def test_subscription_pause_and_permanent_revocation(self):
        previous = {self.capability.pk}

        self.seed_grants(previous)

        proposal = self.review_subscription("paused")

        results = self.compete(
            lambda actor: self.revoke(
                actor,
                previous,
                previous,
            ),
            lambda actor: self.confirm_subscription(proposal),
        )

        self.assertEqual(
            results,
            ["saved", "saved"],
        )

        self.subscription.refresh_from_db()

        self.assertFalse(self.subscription.is_active)
        self.assertEqual(self.selected(), set())

        restore = self.review_subscription("active")

        self.confirm_subscription(restore)

        self.subscription.refresh_from_db()

        self.assertTrue(self.subscription.is_active)
        self.assertEqual(self.selected(), set())
        self.assertFalse(self.resolve_runtime().granted)

    def test_restoration_invalidates_stale_permission_review(self):
        pause = self.review_subscription("paused")

        self.confirm_subscription(pause)

        reviewed = editable_administrator_capabilities(
            self.business.pk,
        )

        self.assertNotIn(
            self.capability.pk,
            reviewed,
        )

        restore = self.review_subscription("active")

        self.confirm_subscription(restore)

        from apps.core.administrator_capability_access import (
            replace_administrator_capabilities,
        )

        with self.assertRaises(ValidationError):
            replace_administrator_capabilities(
                actor=self.owner,
                business_id=self.business.pk,
                membership_id=self.admin_membership.pk,
                capability_ids=set(),
                expected_selected=set(),
                expected_editable=reviewed,
            )

        self.assertEqual(self.selected(), set())
        self.assertFalse(self.resolve_runtime().granted)
