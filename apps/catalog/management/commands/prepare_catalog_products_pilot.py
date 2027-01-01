"""Local-only page activation for the reviewed product routes."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.accounts.business_access import business_administration_role
from apps.accounts.models import UserStoreAssignment
from apps.audit_logs import services as audit
from apps.catalog.secure_products import PAGE, REVIEWED, enabled
from apps.core.action_registry import CATALOG
from apps.core.entitlements import module_status
from apps.core.models import (
    AdministratorCapabilityGrant, AdministratorPageGrant, RegisteredModule,
    RegisteredPage, ResourceCapability,
)
from apps.core.page_registry import BY_KEY
from apps.core.runtime_module_security import required_runtime_modules
from apps.core.transaction_security import lock_business_for_operation
from apps.organization.models import (
    JobPositionCapability, JobPositionPageAccess, PersonnelCapabilityOverride,
    PersonnelPageOverride,
)
from apps.stores.models import BusinessEntity, Store


class Command(BaseCommand):
    help = "Preview or activate the Products page for a local catalog pilot."

    def add_arguments(self, parser):
        parser.add_argument("--database-name", required=True)
        parser.add_argument("--business-id", type=int, required=True)
        parser.add_argument("--branch-id", type=int, required=True)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument(
            "--activate-reviewed-capabilities", action="store_true",
            help="Explicitly activate only reviewed Products capabilities with no retained grants.",
        )

    def handle(self, *args, **opts):
        if str(connection.settings_dict["NAME"]) != opts["database_name"]:
            raise CommandError("Wrong database.")
        if any(not 0 < opts[key] < 2**63 for key in ("business_id", "branch_id")):
            raise CommandError("Invalid scope.")
        if opts["apply"]:
            host = str(connection.settings_dict.get("HOST") or "").strip().lower()
            if (
                not enabled() or settings.DEBUG is not True
                or getattr(settings, "APP_ENV", None) not in {"development", "test"}
                or connection.vendor != "mysql"
                or host not in {"", "localhost", "127.0.0.1", "::1"}
                or not connection.features.has_select_for_update
            ):
                raise CommandError("Apply requires the enabled pilot and a local development/test MySQL database.")
            # Global capability metadata is a writer, not an operational reader.
            # Take the tenant lock first, then exclusive module locks in canonical
            # order. Do not upgrade a shared runtime lock.
            with transaction.atomic():
                business = lock_business_for_operation(opts["business_id"])
                keys = required_runtime_modules((CATALOG,))
                for key in keys:
                    RegisteredModule.objects.select_for_update().get(pk=key)
                self.inspect(business, opts, apply=True)
            self.stdout.write(self.style.SUCCESS("Local catalog setup completed."))
        else:
            business = BusinessEntity.objects.filter(pk=opts["business_id"], is_active=True).first()
            if not business:
                raise CommandError("Business unavailable.")
            self.inspect(business, opts, apply=False)
            self.stdout.write("PREVIEW ONLY — no records changed.")

    def inspect(self, business, opts, *, apply):
        branch = Store.objects.filter(pk=opts["branch_id"], business_entity=business, is_active=True).first()
        owner = business.primary_owner
        if not branch or not owner or business_administration_role(owner, business.pk) != "owner":
            raise CommandError("Invalid owner or branch.")
        if not UserStoreAssignment.objects.filter(user=owner, store=branch, is_active=True).exists():
            raise CommandError("Assign the owner to the selected branch first.")
        status = module_status(
            business_id=business.pk, key=CATALOG, branch_id=branch.pk, operator_id=owner.pk,
        )
        if not status.entitled or not status.ready:
            raise CommandError(f"Catalog not ready: {status.reason}; missing={status.missing}.")
        pages = RegisteredPage.objects.filter(pk=PAGE, module_id=CATALOG)
        if apply:
            pages = pages.select_for_update()
        page = pages.first()
        if not page:
            raise CommandError("Synchronize the page registry first.")
        actual = set(page.routes.values_list("route_name", "slug"))
        expected = {(route, "") for route in BY_KEY[PAGE].routes}
        if actual != expected or not set(REVIEWED).issubset(BY_KEY[PAGE].routes):
            raise CommandError("Product page route registry does not match deployment.")
        required_actions = {"view", "create", "update", "view_cost", "update_cost", "activate", "deactivate"}
        rows = ResourceCapability.objects.filter(
            resource__module_id=CATALOG, resource__code="products",
            action__code__in=required_actions,
        ).select_related("resource", "action").order_by("pk")
        if apply:
            rows = rows.select_for_update()
        capabilities = {row.action.code: row for row in rows}
        missing = required_actions - capabilities.keys()
        if missing:
            raise CommandError(
                f"Missing registered catalog capabilities: {sorted(missing)}. "
                "Run sync_operational_capabilities --apply first."
            )
        disabled_parent = sorted(
            code for code, row in capabilities.items()
            if not row.resource.is_active or not row.action.is_active
        )
        if disabled_parent:
            raise CommandError(f"Review disabled resource/action definitions: {disabled_parent}")
        inactive = [capabilities[code] for code in sorted(required_actions)
                    if not capabilities[code].is_active]
        if inactive:
            ids = [row.pk for row in inactive]
            if (
                AdministratorCapabilityGrant.objects.filter(capability_id__in=ids).exists()
                or JobPositionCapability.objects.filter(capability_id__in=ids).exists()
                or PersonnelCapabilityOverride.objects.filter(capability_id__in=ids).exists()
            ):
                raise CommandError("Review retained capability grants/overrides before activation.")
            if not opts["activate_reviewed_capabilities"]:
                raise CommandError(
                    f"Inactive reviewed capabilities: {[row.action.code for row in inactive]}. "
                    "Preview with --activate-reviewed-capabilities to review explicit activation."
                )
        if not page.is_active and (
            AdministratorPageGrant.objects.filter(page=page).exists()
            or JobPositionPageAccess.objects.filter(page=page).exists()
            or PersonnelPageOverride.objects.filter(page=page).exists()
        ):
            raise CommandError("Review retained page grants before reactivation.")
        self.stdout.write(f"Business: {business.registered_name} (ID {business.pk})")
        self.stdout.write(f"Branch: {branch.name} (ID {branch.pk})")
        self.stdout.write(f"Products page active: {page.is_active}")
        self.stdout.write("Page and capability activation are global; tenant and action grants still apply.")
        self.stdout.write(
            f"Reviewed product capabilities to activate: {[row.action.code for row in inactive]}"
        )
        if apply:
            for row in inactive:
                row.is_active = True
                row.save(update_fields=["is_active", "updated_at"])
                audit.record(
                    audit.Action.CONFIG, "core", username="local_catalog_pilot_setup",
                    instance=row, old={"is_active": False},
                    new={"is_active": True, "capability": f"{CATALOG}.products.{row.action.code}"},
                    message="Activate reviewed local product catalog capability.",
                )
        if apply and not page.is_active:
            page.is_active = True
            page.save(update_fields=["is_active", "updated_at"])
            audit.record(
                audit.Action.CONFIG, "core", username="local_catalog_pilot_setup", instance=page,
                old={"is_active": False}, new={"is_active": True},
                message="Activate local product catalog pilot.",
            )
        self.stdout.write("No users, grants, subscriptions or products changed.")
