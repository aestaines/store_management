from apps.core.action_registry import REPORT_ACTIONS, REPORTS
from apps.core.store_reports import PAGES, enabled
from .prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Preview branch sales, inventory, purchasing and financial report definitions. Use --apply on a local test database."
    module_key = REPORTS
    area = "reports"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return ({page.key: page for page in PAGES.values()},
                {contract.key: contract for contract in REPORT_ACTIONS})
