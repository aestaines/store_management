"""Local primary-branch POS activation, without staff grants."""
from apps.core.page_registry import BY_KEY
from apps.core.store_pos import PAGE, POS, POS_ACTIONS, ready
from .prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Preview POS page and actions. Use --apply on a local test database."
    module_key = POS
    area = "pos"
    feature_enabled = staticmethod(ready)

    def definitions(self):
        return ({PAGE: BY_KEY[PAGE]}, {action.key: action for action in POS_ACTIONS})
