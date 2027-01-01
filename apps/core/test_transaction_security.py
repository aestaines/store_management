from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase

from apps.core.transaction_security import (
    lock_business_for_operation,
    coordinated_business_transaction,
)


MODULE = "apps.core.transaction_security"


class TransactionSecurityTests(SimpleTestCase):

    def setUp(self):
        self.business = SimpleNamespace(
            pk=1,
            is_active=True,
        )

        self.connection = SimpleNamespace(
            in_atomic_block=True,
            features=SimpleNamespace(
                has_select_for_update=True,
            ),
        )

        connections_patch = patch(
            f"{MODULE}.connections",
            {"default": self.connection},
        )

        connections_patch.start()
        self.addCleanup(connections_patch.stop)

        objects_patch = patch(
            f"{MODULE}.BusinessEntity.objects"
        )

        self.objects = objects_patch.start()
        self.addCleanup(objects_patch.stop)

        self.query = (
            self.objects.using.return_value
            .select_for_update.return_value
            .filter.return_value
        )

        self.query.first.return_value = self.business

    def test_active_business_is_locked(self):
        result = lock_business_for_operation(1)

        self.assertIs(result, self.business)

        self.objects.using.assert_called_once_with(
            "default"
        )

        self.objects.using.return_value \
            .select_for_update.assert_called_once_with()

        self.objects.using.return_value \
            .select_for_update.return_value \
            .filter.assert_called_once_with(
                pk=1,
                is_active=True,
            )

    def test_missing_business_is_denied(self):
        self.query.first.return_value = None

        with self.assertRaises(PermissionDenied):
            lock_business_for_operation(999)

    def test_invalid_business_identifiers(self):
        invalid = (
            None,
            True,
            False,
            0,
            -1,
            "1",
            1.5,
            2**63,
        )

        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(PermissionDenied):
                    lock_business_for_operation(value)

        self.objects.using.assert_not_called()

    def test_requires_active_transaction(self):
        self.connection.in_atomic_block = False

        with self.assertRaises(RuntimeError):
            lock_business_for_operation(1)

        self.objects.using.assert_not_called()

    def test_requires_database_row_lock_support(self):
        self.connection.features.has_select_for_update = False

        with self.assertRaises(RuntimeError):
            lock_business_for_operation(1)

        self.objects.using.assert_not_called()

    @patch(f"{MODULE}.transaction.atomic")
    @patch(f"{MODULE}.lock_business_for_operation")
    def test_context_returns_locked_business(
        self,
        lock_business,
        atomic,
    ):
        lock_business.return_value = self.business

        with coordinated_business_transaction(1) as result:
            self.assertIs(result, self.business)

            atomic.return_value.__enter__ \
                .assert_called_once_with()

            atomic.return_value.__exit__ \
                .assert_not_called()

        atomic.assert_called_once_with(using="default")
        lock_business.assert_called_once_with(1)

        atomic.return_value.__exit__ \
            .assert_called_once_with(None, None, None)

    @patch(f"{MODULE}.transaction.atomic")
    @patch(f"{MODULE}.lock_business_for_operation")
    def test_context_propagates_operation_failure(
        self,
        lock_business,
        atomic,
    ):
        lock_business.return_value = self.business
        atomic.return_value.__exit__.return_value = False

        with self.assertRaises(ValueError):
            with coordinated_business_transaction(1):
                raise ValueError("Operation failed.")

        arguments = (
            atomic.return_value.__exit__.call_args.args
        )

        self.assertIs(arguments[0], ValueError)

    @patch(f"{MODULE}.transaction.atomic")
    @patch(f"{MODULE}.lock_business_for_operation")
    def test_denied_scope_never_executes_operation(
        self,
        lock_business,
        atomic,
    ):
        lock_business.side_effect = PermissionDenied
        atomic.return_value.__exit__.return_value = False

        executed = False

        with self.assertRaises(PermissionDenied):
            with coordinated_business_transaction(1):
                executed = True

        self.assertFalse(executed)
