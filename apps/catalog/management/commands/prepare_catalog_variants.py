from apps.core.action_registry import CATALOG
from apps.core.page_registry import BY_KEY
from apps.core.catalog_config import enabled, variant_contracts
from apps.core.management.commands.prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Prepare variants, barcodes and label printing without assigning permissions."
    module_key = CATALOG
    area = "catalog variants"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return {"catalog.products": BY_KEY["catalog.products"]}, {c.key: c for c in variant_contracts()}
