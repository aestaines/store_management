from apps.core.action_registry import CATALOG
from apps.core.page_registry import BY_KEY
from apps.core.catalog_config import enabled, tool_contracts
from apps.core.management.commands.prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Prepare imports, exports, bulk status and product conversions without assigning permissions."
    module_key = CATALOG
    area = "catalog tools"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return {"catalog.products": BY_KEY["catalog.products"]}, {c.key: c for c in tool_contracts()}
