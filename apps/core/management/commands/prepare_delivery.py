from apps.core.action_registry import DELIVERY, DELIVERY_ACTIONS
from apps.core.page_registry import BY_KEY
from apps.core.store_commerce import enabled
from .prepare_store_inventory import Command as PrepareDefinitions

class Command(PrepareDefinitions):
    help = "Activate reviewed Delivery Management definitions in local development MySQL."
    module_key = DELIVERY
    area = "delivery"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return ({"commerce.delivery": BY_KEY["commerce.delivery"]}, {c.key: c for c in DELIVERY_ACTIONS})
