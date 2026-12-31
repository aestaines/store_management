from django.test import SimpleTestCase
from apps.core.management.commands.check_store_release import schema_errors
from apps.inventory.models import StockCount
from apps.stores.models import Store


class ReleaseSchemaTests(SimpleTestCase):
    def test_detects_drift_even_when_migration_history_is_current(self):
        models = [Store, StockCount]
        columns = {m._meta.db_table: {f.column: None for f in m._meta.local_concrete_fields} for m in models}
        columns["stores_store"]["currency_symbol"] = "utf8mb4"
        self.assertEqual(list(schema_errors(models, columns)), [])
        columns["stores_store"]["currency_symbol"] = "latin1"
        del columns["inventory_stockcount"]["blind"]
        self.assertEqual(list(schema_errors(models, columns)), [
            "stores_store.currency_symbol uses latin1 instead of utf8mb4",
            "Missing column inventory_stockcount.blind",
        ])
