from apps.core.action_registry import TREASURY
from apps.core.page_registry import BY_KEY
from apps.core.store_treasury import PAGES, TREASURY_ACTIONS, enabled
from .prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Preview and activate reviewed Treasury definitions in local development MySQL."
    module_key = TREASURY
    area = "treasury"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return ({key: BY_KEY[key] for key in PAGES}, {c.key: c for c in TREASURY_ACTIONS})
