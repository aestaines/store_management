from apps.core.action_registry import PROMOTIONS
from apps.core.page_registry import BY_KEY
from apps.core.store_promotions import PAGES, PROMOTION_ACTIONS, enabled
from .prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Preview promotions definitions. Use --apply on a local test database."
    module_key = PROMOTIONS
    area = "promotions"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return ({key: BY_KEY[key] for key in PAGES if BY_KEY[key].module == self.module_key},
                {c.key: c for c in PROMOTION_ACTIONS if c.module == self.module_key})
