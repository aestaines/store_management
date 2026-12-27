from apps.core.action_registry import CATALOG, action_for
from apps.core.page_registry import BY_KEY
from apps.core.catalog_config import enabled
from apps.core.management.commands.prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Prepare variant creation without assigning permissions."
    module_key = CATALOG
    area = "catalog variants"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        action = action_for(CATALOG, "variants", "create")
        return {"catalog.products": BY_KEY["catalog.products"]}, {action.key: action}
