from apps.core.action_registry import EXPENSES
from apps.core.page_registry import BY_KEY
from apps.core.store_expenses import PAGES, EXPENSE_ACTIONS, enabled
from .prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Preview expenses definitions. Use --apply on a local test database."
    module_key = EXPENSES
    area = "expenses"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return ({key: BY_KEY[key] for key in PAGES if BY_KEY[key].module == self.module_key},
                {c.key: c for c in EXPENSE_ACTIONS if c.module == self.module_key})
