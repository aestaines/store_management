"""Read-only preflight for the database used by the running installation."""
from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


def schema_errors(models, columns):
    for model in models:
        table = model._meta.db_table
        if table not in columns:
            yield f"Missing table {table}"
            continue
        for field in model._meta.local_concrete_fields:
            name = field.column
            if name not in columns[table]:
                yield f"Missing column {table}.{name}"
            elif columns[table][name] not in (None, "utf8mb4"):
                yield f"{table}.{name} uses {columns[table][name]} instead of utf8mb4"


class Command(BaseCommand):
    help = "Check Store Management migrations, model columns and Unicode support without modifying data."

    def handle(self, *args, **options):
        if connection.vendor != "mysql":
            raise CommandError("Run this check against the intended MySQL or MariaDB installation.")
        executor = MigrationExecutor(connection)
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
        errors = []
        if pending:
            errors.append(f"{len(pending)} pending migrations. Review manage.py migrate --plan.")
        models = [m for m in apps.get_models(include_auto_created=True) if m._meta.can_migrate(connection)]
        columns = {}
        with connection.cursor() as cursor:
            cursor.execute("SELECT @@character_set_database")
            charset = cursor.fetchone()[0]
            if charset != "utf8mb4":
                errors.append(f"Database default is {charset}. Use utf8mb4 for new tables.")
            cursor.execute("SELECT TABLE_NAME, COLUMN_NAME, CHARACTER_SET_NAME FROM information_schema.COLUMNS "
                           "WHERE TABLE_SCHEMA = DATABASE()")
            for table, name, encoding in cursor:
                columns.setdefault(table, {})[name] = encoding
        errors.extend(schema_errors(models, columns))
        if errors:
            for error in errors[:20]:
                self.stderr.write(error)
            raise CommandError(f"{len(errors)} issues. Check the target database and restore a backup in staging "
                               "before correcting schema or encoding. Changing the database default alone "
                               "does not convert existing columns.")
        self.stdout.write(self.style.SUCCESS(
            f"Store database check passed for {len(models)} tables. No pending migrations or missing model "
            "columns. Text columns and database default use utf8mb4."))
