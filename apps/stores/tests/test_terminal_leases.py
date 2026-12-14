from datetime import timedelta
import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.stores.models import POSTerminal, POSTerminalLease, Store
from apps.stores.terminal_services import (
    TerminalLeaseError,
    acquire_terminal,
    release_terminal,
    renew_terminal_lease,
)


User = get_user_model()


class POSTerminalLeaseServiceTests(TestCase):
    def setUp(self):
        self.store = Store.objects.create(name="Main", code="MAIN")
        self.terminal = POSTerminal.objects.create(
            store=self.store,
            code="POS01",
            name="Front Counter",
        )
        self.cashier_a = User.objects.create_user(
            username="cashier-a",
            email="cashier-a@example.com",
            password="test-password",
        )
        self.cashier_b = User.objects.create_user(
            username="cashier-b",
            email="cashier-b@example.com",
            password="test-password",
        )

    def test_first_browser_session_acquires_terminal(self):
        lease, acquired = acquire_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_a,
            session_key="browser-session-a",
        )

        self.assertTrue(acquired)
        self.assertEqual(lease.user, self.cashier_a)
        self.assertEqual(lease.session_key, "browser-session-a")
        self.assertGreater(lease.expires_at, timezone.now())

    def test_second_user_cannot_acquire_an_active_terminal_lease(self):
        acquire_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_a,
            session_key="browser-session-a",
        )

        with self.assertRaisesMessage(TerminalLeaseError, "currently in use"):
            acquire_terminal(
                terminal_id=self.terminal.pk,
                user=self.cashier_b,
                session_key="browser-session-b",
            )

        self.assertEqual(POSTerminalLease.objects.count(), 1)
        self.assertEqual(POSTerminalLease.objects.get().user, self.cashier_a)

    def test_same_browser_session_can_reacquire_and_renew_its_lease(self):
        first, acquired = acquire_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_a,
            session_key="browser-session-a",
        )
        token = first.token

        second, acquired_again = acquire_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_a,
            session_key="browser-session-a",
        )

        self.assertTrue(acquired)
        self.assertFalse(acquired_again)
        self.assertEqual(second.pk, first.pk)
        self.assertEqual(second.token, token)

    def test_expired_lease_can_be_acquired_by_another_session(self):
        lease, _ = acquire_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_a,
            session_key="browser-session-a",
        )
        lease.expires_at = timezone.now() - timedelta(seconds=1)
        lease.save(update_fields=["expires_at"])

        replacement, acquired = acquire_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_b,
            session_key="browser-session-b",
        )

        self.assertTrue(acquired)
        self.assertEqual(replacement.user, self.cashier_b)
        self.assertNotEqual(replacement.token, lease.token)

    def test_heartbeat_requires_current_unexpired_lease_token(self):
        lease, _ = acquire_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_a,
            session_key="browser-session-a",
        )

        renewed = renew_terminal_lease(
            terminal_id=self.terminal.pk,
            user=self.cashier_a,
            session_key="browser-session-a",
            token=lease.token,
        )
        self.assertGreater(renewed.expires_at, lease.expires_at)

        with self.assertRaises(TerminalLeaseError):
            renew_terminal_lease(
                terminal_id=self.terminal.pk,
                user=self.cashier_a,
                session_key="browser-session-a",
                token=uuid.uuid4(),
            )

    def test_expired_lease_cannot_be_renewed(self):
        lease, _ = acquire_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_a,
            session_key="browser-session-a",
        )
        lease.expires_at = timezone.now() - timedelta(seconds=1)
        lease.save(update_fields=["expires_at"])

        with self.assertRaisesMessage(TerminalLeaseError, "session has expired"):
            renew_terminal_lease(
                terminal_id=self.terminal.pk,
                user=self.cashier_a,
                session_key="browser-session-a",
                token=lease.token,
            )

    def test_only_current_owner_can_release_terminal(self):
        lease, _ = acquire_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_a,
            session_key="browser-session-a",
        )

        self.assertFalse(release_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_b,
            session_key="browser-session-b",
            token=lease.token,
        ))
        self.assertTrue(POSTerminalLease.objects.filter(pk=lease.pk).exists())

        self.assertTrue(release_terminal(
            terminal_id=self.terminal.pk,
            user=self.cashier_a,
            session_key="browser-session-a",
            token=lease.token,
        ))
        self.assertFalse(POSTerminalLease.objects.exists())

    def test_inactive_terminal_cannot_be_acquired(self):
        self.terminal.is_active = False
        self.terminal.save(update_fields=["is_active"])

        with self.assertRaisesMessage(TerminalLeaseError, "unavailable or inactive"):
            acquire_terminal(
                terminal_id=self.terminal.pk,
                user=self.cashier_a,
                session_key="browser-session-a",
            )

    def test_terminal_without_browser_session_cannot_be_acquired(self):
        with self.assertRaisesMessage(TerminalLeaseError, "session is not ready"):
            acquire_terminal(
                terminal_id=self.terminal.pk,
                user=self.cashier_a,
                session_key="",
            )
