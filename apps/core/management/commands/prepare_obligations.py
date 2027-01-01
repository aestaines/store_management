from apps.core.action_registry import OBLIGATIONS
from apps.core.page_registry import BY_KEY
from apps.core.store_obligations import PAGES, OBLIGATION_ACTIONS, enabled
from .prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Preview and activate Financial Obligations definitions in local development MySQL."
    module_key = OBLIGATIONS
    area = "obligations"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return ({key: BY_KEY[key] for key in PAGES}, {c.key: c for c in OBLIGATION_ACTIONS})
