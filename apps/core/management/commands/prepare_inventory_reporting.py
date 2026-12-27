from apps.core.page_registry import BY_KEY
from apps.core.store_inventory import reporting_contracts
from .prepare_store_inventory import Command as PrepareInventory


class Command(PrepareInventory):
    help = "Prepare valuation and export definitions without assigning inventory grants."
    area = "inventory reporting"

    def definitions(self):
        pages = {key: BY_KEY[key] for key in ("inventory.overview", "inventory.movements")}
        return pages, {contract.key: contract for contract in reporting_contracts()}
