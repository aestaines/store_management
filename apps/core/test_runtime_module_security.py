"""Real database tests for shared runtime module coordination."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

from django.core.exceptions import PermissionDenied
from django.db import (
    connection,
    connections,
    close_old_connections,
    transaction,
)
from django.test import TransactionTestCase, skipUnlessDBFeature

from apps.core.models import RegisteredModule
from apps.core.registry import synchronize
from apps.core.runtime_module_security import (
    lock_runtime_modules,
    required_runtime_modules,
)


@skipUnlessDBFeature("has_select_for_update")
class RuntimeModuleSecurityTests(TransactionTestCase):

    MODULE = "aes.retail.catalog"

    def setUp(self):
        if connection.vendor != "mysql":
            self.skipTest("MySQL or MariaDB required.")

        synchronize(dry_run=False)

    def test_dependency_closure_is_deterministic(self):
        keys = required_runtime_modules([self.MODULE])

        self.assertIn(self.MODULE, keys)
        self.assertEqual(keys, tuple(sorted(set(keys))))

    def test_unknown_module_is_denied(self):
        with self.assertRaises(PermissionDenied):
            required_runtime_modules(["unknown.module"])

    def test_platform_module_is_denied(self):
        with self.assertRaises(PermissionDenied):
            required_runtime_modules(["aes.platform.users"])

    def test_empty_modules_are_denied(self):
        with self.assertRaises(PermissionDenied):
            required_runtime_modules([])

    def test_transaction_is_required(self):
        with self.assertRaises(RuntimeError):
            lock_runtime_modules([self.MODULE])

    def test_missing_registry_row_is_denied(self):
        RegisteredModule.objects.filter(
            pk=self.MODULE,
        ).delete()

        with self.assertRaises(PermissionDenied):
            with transaction.atomic():
                lock_runtime_modules([self.MODULE])

    def test_shared_module_locks_are_concurrent(self):
        completed = Event()

        def worker():
            close_old_connections()

            try:
                with transaction.atomic():
                    lock_runtime_modules([self.MODULE])
                    completed.set()
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic():
                lock_runtime_modules([self.MODULE])

                future = executor.submit(worker)

                self.assertTrue(
                    completed.wait(10),
                    "Shared locks unexpectedly blocked each other.",
                )

            future.result(timeout=15)

    def test_exclusive_writer_waits_for_runtime_lock(self):
        attempting = Event()
        acquired = Event()

        def observe(execute, sql, params, many, context):
            locking = "FOR UPDATE" in sql.upper()

            if locking:
                attempting.set()

            result = execute(sql, params, many, context)

            if locking:
                acquired.set()

            return result

        def worker():
            close_old_connections()

            try:
                with connections["default"].execute_wrapper(
                    observe,
                ):
                    with transaction.atomic():
                        row = (
                            RegisteredModule.objects
                            .select_for_update()
                            .get(pk=self.MODULE)
                        )

                        row.enabled = False
                        row.save(update_fields=["enabled"])
            finally:
                connections["default"].close()

        with ThreadPoolExecutor(max_workers=1) as executor:
            with transaction.atomic():
                lock_runtime_modules([self.MODULE])

                future = executor.submit(worker)

                self.assertTrue(attempting.wait(10))
                self.assertFalse(acquired.wait(0.5))

            future.result(timeout=15)

        self.assertTrue(acquired.is_set())

        self.assertFalse(
            RegisteredModule.objects.get(
                pk=self.MODULE,
            ).enabled
        )
