"""Application presentation metadata; never an authorization or entitlement grant.

Keep module identifiers stable. Unreviewed workspaces have no launch route.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Application:
    key: str
    label: str
    description: str
    icon: str
    modules: tuple[str, ...] = ()
    status: str = "planned"
    order: int = 100


APPLICATIONS = (
    Application("retail_pos", "Retail & POS", "Retail sales and checkout",
                "fa-cash-register", ("aes.retail.pos", "aes.retail.sales", "aes.retail.promotions"), "development", 10),
    Application("inventory", "Inventory", "Catalog and stock management",
                "fa-boxes-stacked", ("aes.retail.catalog", "aes.retail.inventory"), "development", 20),
    Application("ecommerce", "E-commerce & Online Ordering", "Online storefronts, quotations and customer orders",
                "fa-bag-shopping", ("aes.commerce.orders",), "development", 25),
    Application("delivery", "Delivery Management", "Driver assignments and delivery fulfillment",
                "fa-truck", ("aes.commerce.delivery",), "development", 27),
    Application("procurement", "Procurement", "Suppliers and purchasing",
                "fa-truck", ("aes.retail.suppliers", "aes.retail.purchases"), "development", 30),
    Application("business_admin", "Business Administration", "Organization and personnel",
                "fa-sitemap", ("aes.platform.organization", "aes.platform.personnel", "aes.platform.settings"), "development", 40),
    Application("collaboration", "Collaboration", "Business mail and chat",
                "fa-envelope", ("aes.platform.collaboration",), "development", 50),
    Application("hris", "HRIS", "Human resources", "fa-users", order=60),
    Application("attendance", "Time & Attendance", "Work schedules and time records", "fa-clock", order=70),
    Application("payroll", "Payroll", "Compensation and benefits", "fa-wallet", order=80),
    Application("accounting", "Accounting", "Financial management", "fa-calculator", ("aes.platform.treasury", "aes.platform.obligations"), "development", 90),
    Application("education", "Education", "School management and enrollment", "fa-graduation-cap", order=100),
    Application("transportation", "Transportation", "Fleet and transport services", "fa-bus", order=110),
    Application("automotive", "Automotive Services", "Vehicle and workshop services", "fa-wrench", order=120),
)


def validate_applications(applications, module_definitions):
    """Validate metadata against trusted module definitions without database writes.

    Lifecycle is deliberately limited to non-launchable states in this batch.
    Module references describe grouping only, not a required entitlement set.
    """
    result = {}
    for app in applications:
        if (not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", app.key)
                or app.key in result or not app.label.strip()
                or not app.description.strip()
                or not re.fullmatch(r"fa-[a-z0-9-]+", app.icon)
                or app.status not in {"planned", "development"}
                or type(app.order) is not int or app.order < 0):
            raise ValueError(f"Invalid application metadata: {app.key}")
        if len(set(app.modules)) != len(app.modules):
            raise ValueError(f"Duplicate module reference: {app.key}")
        if set(app.modules) - module_definitions.keys():
            raise ValueError(f"Unknown module reference: {app.key}")
        if "aes.platform.users" in app.modules:
            raise ValueError(f"Platform-only module reference: {app.key}")
        if app.status == "development" and not app.modules:
            raise ValueError(f"Development application lacks modules: {app.key}")
        result[app.key] = app
    return dict(sorted(result.items(), key=lambda item: (item[1].order, item[0])))
