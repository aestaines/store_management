"""Prepare the read-only sales workspace without assigning staff access."""
from apps.core.action_registry import SALES, SALES_ACTIONS
from apps.core.page_registry import BY_KEY
from apps.core.store_sales import PAGES, enabled
from .prepare_store_inventory import Command as PrepareDefinitions


class Command(PrepareDefinitions):
    help = "Preview the five read-only Sales pages and their permissions. Use --apply on a local test database."
    module_key = SALES
    area = "sales"
    feature_enabled = staticmethod(enabled)

    def definitions(self):
        return ({key: BY_KEY[key] for key in PAGES}, {action.key: action for action in SALES_ACTIONS})
