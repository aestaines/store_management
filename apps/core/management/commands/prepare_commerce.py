from apps.core.action_registry import COMMERCE, COMMERCE_ACTIONS
from apps.core.store_commerce import PAGE, enabled
from .prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Activate reviewed E-commerce order-request definitions in local development MySQL."
    module_key = COMMERCE
    area = "commerce"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return ({PAGE.key: PAGE}, {c.key: c for c in COMMERCE_ACTIONS})
