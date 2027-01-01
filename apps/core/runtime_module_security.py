"""Shared runtime module coordination for MySQL and MariaDB.

A module lock is not an authorization grant.
Callers must perform fresh authorization after acquiring locks.
"""

from contextlib import contextmanager

from django.core.exceptions import PermissionDenied
from django.db import connections, transaction

from .models import RegisteredModule
from .module_manifests import PLUGINS
from .registry import validate
from .transaction_security import lock_business_for_operation


def required_runtime_modules(module_keys):
    """Resolve the dependency closure from trusted manifests."""

    if not isinstance(
        module_keys, (tuple, list, set, frozenset)
    ) or not module_keys:
        raise PermissionDenied("Missing runtime modules.")

    definitions = validate(PLUGINS)
    pending = list(module_keys)
    required = set()

    while pending:
        key = pending.pop()

        if type(key) is not str or key not in definitions:
            raise PermissionDenied("Unknown runtime module.")

        if key == "aes.platform.users":
            raise PermissionDenied("Platform-only module.")

        if not definitions[key]["deployable"]:
            raise PermissionDenied("Module is not deployable.")

        if key not in required:
            required.add(key)
            pending.extend(definitions[key]["requires"])

    return tuple(sorted(required))


def lock_runtime_modules(module_keys):
    """Acquire shared locks until the enclosing transaction ends."""

    connection = connections["default"]

    if not connection.in_atomic_block:
        raise RuntimeError(
            "Runtime coordination requires an active transaction."
        )

    if connection.vendor != "mysql":
        raise RuntimeError(
            "Shared runtime locking requires MySQL or MariaDB."
        )

    if connection.isolation_level != "read committed":
        raise RuntimeError(
            "Runtime coordination requires READ COMMITTED isolation."
        )

    keys = required_runtime_modules(module_keys)

    table = connection.ops.quote_name(
        RegisteredModule._meta.db_table
    )

    column = connection.ops.quote_name(
        RegisteredModule._meta.pk.column
    )

    sql = (
        f"SELECT {column} FROM {table} "
        f"WHERE {column} = %s LOCK IN SHARE MODE"
    )

    with connection.cursor() as cursor:
        for key in keys:
            cursor.execute(sql, [key])

            if cursor.fetchone() is None:
                raise PermissionDenied(
                    "Required runtime module is unavailable."
                )

    return keys


@contextmanager
def coordinated_runtime_transaction(
    business_id,
    module_keys,
):
    """Coordinate tenant and module scope before authorization."""

    with transaction.atomic(using="default"):
        business = lock_business_for_operation(business_id)

        lock_runtime_modules(module_keys)

        yield business
