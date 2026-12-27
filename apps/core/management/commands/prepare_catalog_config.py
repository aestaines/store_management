from apps.core.action_registry import CATALOG, CONFIG_ACTIONS
from apps.core.page_registry import BY_KEY
from apps.core.catalog_config import PAGES, enabled
from .prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Preview catalog configuration pages and actions. No user grants are assigned."
    module_key = CATALOG
    area = "catalog configuration"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return ({key: BY_KEY[key] for key in PAGES}, {c.key: c for c in CONFIG_ACTIONS})
