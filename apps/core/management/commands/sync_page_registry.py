from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.core.models import AdministratorPageGrant, PageRoute, RegisteredModule, RegisteredPage
from apps.organization.models import JobPositionPageAccess, PersonnelPageOverride
from apps.core.page_registry import PAGES, build_indexes
from apps.core.module_manifests import PLUGINS
from apps.core.registry import validate


class Command(BaseCommand):
    help = "Preview or synchronize trusted page metadata. Never assigns permissions."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--prospective-modules", action="store_true",
                            help="Preview against validated module manifests without writing module rows.")

    @transaction.atomic
    def handle(self, *args, **options):
        apply = options["apply"]
        definitions, selectors = build_indexes(PAGES)
        if apply and options["prospective_modules"]:
            raise CommandError("--prospective-modules is preview-only.")
        module_query = RegisteredModule.objects.order_by("pk")
        page_query = RegisteredPage.objects.all()
        route_query = PageRoute.objects.all()
        if apply:
            module_query = module_query.select_for_update()
            page_query = page_query.select_for_update()
            route_query = route_query.select_for_update()
        modules = set(module_query.values_list("pk", flat=True))
        if options["prospective_modules"]:
            modules.update(validate(PLUGINS))
        missing = sorted({p.module for p in PAGES} - modules)
        if missing:
            raise CommandError("Register modules first: " + ", ".join(missing))

        existing = {p.pk: p for p in page_query}
        routes = {(r.route_name, r.slug): r for r in route_query}
        changes = []
        # Reject identity changes rather than silently transferring existing grants.
        for key, definition in definitions.items():
            old = existing.get(key)
            if old and old.module_id != definition.module:
                raise CommandError("Page module changed: " + key)
        for (route, slug), definition in selectors.items():
            old = routes.get((route, slug or ""))
            if old and old.page_id != definition.key:
                raise CommandError("Route ownership changed: " + route)
            page = existing.get(definition.key)
            if old is None and page is not None and page.is_active:
                hint = ("; run register_expense_request_routes (preview), then register_expense_request_routes --apply"
                        if definition.key == "business.expenses" and not slug
                        and route in {"expenses:request_list", "expenses:request_submit"} else "")
                raise CommandError("Review route expansion of active page before synchronization: " + definition.key + " / " + route + hint)
            if old is None and page is not None and not page.is_active:
                if (JobPositionPageAccess.objects.filter(page_id=page.pk).exists()
                        or PersonnelPageOverride.objects.filter(page_id=page.pk).exists()
                        or AdministratorPageGrant.objects.filter(page_id=page.pk).exists()):
                    raise CommandError("Review route expansion of inactive page with retained grants: " + definition.key + " / " + route)
        desired = {(route, slug or "") for route, slug in selectors}
        stale = set(routes) - desired
        # Retain historical pages, but remove obsolete route selectors.
        for selector in sorted(stale):
            changes.append("Remove obsolete route " + repr(selector))
            if apply:
                routes[selector].delete()
        for key, old in sorted(existing.items()):
            if key not in definitions and old.is_active:
                changes.append("Deactivate obsolete page " + key)
                if apply:
                    old.is_active = False
                    old.save(update_fields=["is_active", "updated_at"])
        for key, definition in definitions.items():
            old = existing.get(key)
            if old is None:
                changes.append("Register inactive page " + key)
                if apply:
                    RegisteredPage.objects.create(key=key, module_id=definition.module,
                                                  label=definition.label, is_active=False)
            elif old.label != definition.label:
                changes.append("Update label " + key)
                if apply:
                    old.label = definition.label
                    old.save(update_fields=["label", "updated_at"])
        for (route, slug), definition in selectors.items():
            if (route, slug or "") not in routes:
                changes.append("Register route " + route + (":" + slug if slug else ""))
                if apply:
                    PageRoute.objects.create(page_id=definition.key, route_name=route, slug=slug or "")
        for change in changes:
            self.stdout.write(change)
        self.stdout.write(f"{'Applied' if apply else 'Preview'} {len(changes)} change(s). No grants assigned.")
