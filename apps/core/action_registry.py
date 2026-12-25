"""Trusted action contracts.

Registration describes a supported operation.
It does not grant access or activate runtime enforcement.
"""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class ActionContract:
    module: str
    resource: str
    action: str
    label: str

    @property
    def key(self):
        return f"{self.module}.{self.resource}.{self.action}"


INVENTORY = "aes.retail.inventory"

INVENTORY_ACTIONS = (
    ActionContract(INVENTORY, "stock", "view", "View stock"),
    ActionContract(INVENTORY, "stock", "adjust", "Adjust stock"),
    ActionContract(INVENTORY, "movements", "view", "View stock movements"),
    ActionContract(INVENTORY, "transfers", "view", "View stock transfers"),
    ActionContract(INVENTORY, "transfers", "create", "Create stock transfer"),
    ActionContract(INVENTORY, "counts", "view", "View stock counts"),
    ActionContract(INVENTORY, "counts", "create", "Create stock count"),
    ActionContract(INVENTORY, "expiry", "view", "View expiration tracking"),
    ActionContract(INVENTORY, "expiry", "export", "Export expiration records"),
)


def build_action_index(contracts):
    index = {}

    for contract in contracts:
        if not all((
            contract.module,
            contract.resource,
            contract.action,
            contract.label,
        )):
            raise ValueError("Incomplete action contract.")

        if contract.key in index:
            raise ValueError(
                f"Duplicate action contract: {contract.key}"
            )

        index[contract.key] = contract

    return MappingProxyType(index)


ACTION_CONTRACTS = INVENTORY_ACTIONS

BY_KEY = build_action_index(ACTION_CONTRACTS)


def action_for(module, resource, action):
    """Return an exact contract, or None for unknown actions."""
    return BY_KEY.get(f"{module}.{resource}.{action}")
