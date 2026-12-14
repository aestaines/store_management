import json

from django.test import Client
from django.urls import reverse

from apps.core.factories import make_store
from apps.core.testing import RoleTestCase
from apps.stores.models import POSTerminal, POSTerminalLease


class POSTerminalLeaseAPITests(RoleTestCase):
    def setUp(self):
        self.store, self.warehouse = make_store()
        self.terminal_one = POSTerminal.objects.create(
            store=self.store, code="POS01", name="Front Counter", is_default=True
        )
        self.terminal_two = POSTerminal.objects.create(
            store=self.store, code="POS02", name="Side Counter"
        )
        self.client.force_login(self.cashier)

    def post_json(self, client, url_name, payload):
        return client.post(
            reverse(url_name),
            data=json.dumps(payload),
            content_type="application/json",
        )

    def test_terminal_options_show_available_terminals_and_default(self):
        response = self.client.get(reverse("sales:api_terminal_options"))

        self.assertEqual(response.status_code, 200)
        terminals = response.json()["terminals"]
        self.assertEqual(len(terminals), 2)
        self.assertTrue(next(t for t in terminals if t["id"] == self.terminal_one.pk)["is_default"])

    def test_terminal_options_distinguish_this_browser_from_another_browser(self):
        acquired = self.post_json(
            self.client,
            "sales:api_terminal_acquire",
            {"terminal_id": self.terminal_one.pk},
        )
        self.assertEqual(acquired.status_code, 200)

        own_options = self.client.get(reverse("sales:api_terminal_options")).json()["terminals"]
        own_terminal = next(t for t in own_options if t["id"] == self.terminal_one.pk)
        self.assertFalse(own_terminal["in_use"])
        self.assertTrue(own_terminal["owned_by_me"])

        other_client = Client()
        other_client.force_login(self.cashier)
        other_options = other_client.get(reverse("sales:api_terminal_options")).json()["terminals"]
        occupied_terminal = next(t for t in other_options if t["id"] == self.terminal_one.pk)
        self.assertTrue(occupied_terminal["in_use"])
        self.assertEqual(occupied_terminal["occupied_by"], self.cashier.get_username())

    def test_one_browser_session_cannot_acquire_a_second_terminal_without_releasing_first(self):
        first = self.post_json(
            self.client,
            "sales:api_terminal_acquire",
            {"terminal_id": self.terminal_one.pk},
        )
        second = self.post_json(
            self.client,
            "sales:api_terminal_acquire",
            {"terminal_id": self.terminal_two.pk},
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 409)
        self.assertEqual(POSTerminalLease.objects.count(), 1)

    def test_same_account_in_another_browser_session_cannot_acquire_same_terminal(self):
        first = self.post_json(
            self.client,
            "sales:api_terminal_acquire",
            {"terminal_id": self.terminal_one.pk},
        )
        self.assertEqual(first.status_code, 200)

        second_client = Client()
        second_client.force_login(self.cashier)
        second = self.post_json(
            second_client,
            "sales:api_terminal_acquire",
            {"terminal_id": self.terminal_one.pk},
        )

        self.assertEqual(second.status_code, 409)
        self.assertEqual(POSTerminalLease.objects.count(), 1)

    def test_same_account_can_acquire_a_different_terminal_in_another_session(self):
        first = self.post_json(
            self.client,
            "sales:api_terminal_acquire",
            {"terminal_id": self.terminal_one.pk},
        )
        second_client = Client()
        second_client.force_login(self.cashier)
        second = self.post_json(
            second_client,
            "sales:api_terminal_acquire",
            {"terminal_id": self.terminal_two.pk},
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(POSTerminalLease.objects.count(), 2)

    def test_heartbeat_and_release_require_the_acquiring_browser_session(self):
        acquired = self.post_json(
            self.client,
            "sales:api_terminal_acquire",
            {"terminal_id": self.terminal_one.pk},
        )
        token = acquired.json()["token"]
        payload = {"terminal_id": self.terminal_one.pk, "token": token}

        heartbeat = self.post_json(self.client, "sales:api_terminal_heartbeat", payload)
        self.assertEqual(heartbeat.status_code, 200)

        other_client = Client()
        other_client.force_login(self.cashier)
        release_other = self.post_json(other_client, "sales:api_terminal_release", payload)
        self.assertFalse(release_other.json()["ok"])
        self.assertTrue(POSTerminalLease.objects.filter(terminal=self.terminal_one).exists())

        released = self.post_json(self.client, "sales:api_terminal_release", payload)
        self.assertTrue(released.json()["ok"])
        self.assertFalse(POSTerminalLease.objects.filter(terminal=self.terminal_one).exists())
