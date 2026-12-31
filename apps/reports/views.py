import datetime as dt

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone

from apps.core.store_reports import EXPENSE_SLUGS, INVENTORY_SLUGS, PROFIT, PURCHASE_SOURCES, access
from apps.purchases.models import PurchaseOrder
from apps.core.exporting import export_response
from apps.core.utils import listing_pagination, parse_date

from .scope import ReportScope
from .registry import BY_SLUG, REPORTS, allowed

ANY_REPORT = ("accounts.view_reports", "accounts.view_financial_reports", "accounts.manage_purchases")


def table_rows(data, query):
    """Keep batch actions attached to the same records through sorting and filtering."""
    term = query.get("q", "").strip()[:100].casefold()
    order = query.get("sort", "")
    rows = list(zip(data.rows, data.level_ids or [None] * len(data.rows), strict=True))
    if term:
        def text(value):
            if isinstance(value, dt.datetime) and timezone.is_aware(value):
                return timezone.localtime(value).strftime("%Y-%m-%d %H:%M")
            return str(value).casefold()

        rows = [(row, key) for row, key in rows
                if any(term in text(value) for value in row if value is not None)]
    columns = []
    for index, title in enumerate(data.headers):
        number = str(index + 1)
        direction = "ascending" if order == number else "descending" if order == "-" + number else "none"
        columns.append((title, direction, "-" + number if direction == "ascending" else number))
        if direction != "none":
            def sort_value(pair):
                value = pair[0][index]
                if isinstance(value, str):
                    return (1, value.casefold())
                if isinstance(value, dt.date):
                    return (2, value.isoformat())
                return (0, value)
            present = [pair for pair in rows if pair[0][index] is not None]
            present.sort(key=sort_value, reverse=direction == "descending")
            rows = present + [pair for pair in rows if pair[0][index] is None]
    return rows, columns


def date_presets(today):
    month = today.replace(day=1)
    last = month - dt.timedelta(days=1)
    return [("Today", today, today), ("Last 7 days", today - dt.timedelta(days=6), today),
            ("This month", month, today), ("Last month", last.replace(day=1), last)]


@access(*ANY_REPORT)
def index(request):
    visible = getattr(request, "report_slugs", None)
    if visible is None:
        ReportScope(request)
    groups = {}
    for report in REPORTS:
        if (report.slug in visible if visible is not None else allowed(request.user, report)):
            groups.setdefault(report.group, []).append(report)
    menu_reports = PROFIT in visible if visible is not None else request.user.has_perm("accounts.view_cost_price")
    from apps.accounts.business_access import business_administration_role
    owner = (visible is not None and menu_reports
             and business_administration_role(request.user, request.report_workspace.business_id) == "owner")
    return render(request, "reports/index.html", {
        "velocity_visible": visible is not None and {"stock-current", "stock-movements"}.issubset(visible),
        "groups": groups, "menu_reports": menu_reports, "owner_dashboard": owner,
    })


@access(*ANY_REPORT)
def report_view(request, slug):
    report = BY_SLUG.get(slug)
    if report is None:
        raise Http404("Unknown report")
    workspace = getattr(request, "report_workspace", None)
    if workspace is None and not allowed(request.user, report):
        raise PermissionDenied
    if "dashboard" in request.GET:
        if slug != PROFIT or not workspace:
            raise PermissionDenied
        from .owner import dashboard
        return dashboard(request, workspace, date_presets(timezone.localdate()))
    today = timezone.localdate()
    velocity = "velocity" in request.GET
    if velocity:
        if not workspace or slug != "stock-movements":
            raise PermissionDenied
        from .velocity import definition
        report = definition(report)
    default_start = today - dt.timedelta(days=29) if velocity else today.replace(day=1)
    start = parse_date(request.GET.get("from", "")) or default_start
    end = parse_date(request.GET.get("to", "")) or today
    inventory = workspace is not None and slug in INVENTORY_SLUGS
    purchasing = workspace is not None and slug in PURCHASE_SOURCES
    locations = []
    filters = list(report.options)
    kitchen = slug == "sales-summary" and request.GET.get("period") in {"kitchen", "delays"}
    if slug == "sales-summary":
        targets = [(str(n), f"{n} min") for n in (15, 5, 10, 20, 30, 45, 60)]
        if request.GET.get("target", "15") not in dict(targets):
            raise PermissionDenied
        if kitchen or "target" in request.GET:
            filters.append(("target", "Prep target", targets))
    if slug == PROFIT and workspace is None and not request.user.has_perm("accounts.view_cost_price"):
        if request.GET.get("breakdown", "summary") != "summary":
            raise PermissionDenied
        filters = []
    if workspace and slug in {"sales-by-product", "sales-by-category"}:
        filters.append(("basis", "Returns", [
            ("refund", "By refund date"), ("sale", "Against original sales (all returns)"),
        ]))
    if workspace and slug in EXPENSE_SLUGS:
        from apps.expenses.models import ExpenseCategory
        categories = ExpenseCategory.objects.filter(
            business_entity_id=workspace.business_id, expenses__store_id=workspace.branch_id,
        ).order_by("name").values_list("pk", "name").distinct()
        filters.append(("category", "Category", [("", "All categories"), *((str(k), v) for k, v in categories)]))
    if purchasing and slug == "purchase-history":
        filters.append(("status", "Order status", [("", "All statuses"), *PurchaseOrder.Status.choices]))
    if purchasing and slug == "supplier-balances":
        filters.append(("balance", "Balance", [
            ("due", "Payment due"), ("credit", "Credit available"), ("settled", "Settled"), ("all", "All balances"),
        ]))
    if workspace:
        options = {name: dict(choices) for name, _, choices in filters}
        accepted = {"export", "page", "per_page", "sort", "q", *options}
        if velocity:
            accepted.add("velocity")
        if report.dates:
            accepted.update(("from", "to"))
        if inventory or purchasing:
            accepted.add("location")
        if purchasing:
            accepted.add("supplier")
        if (set(request.GET) - accepted
                or any(request.GET.get(k) and not parse_date(request.GET[k]) for k in ("from", "to"))
                or any(k in request.GET and request.GET[k] not in choices for k, choices in options.items())
                or min(start, end).year < 1000 or max(start, end).year >= 9999):
            raise PermissionDenied
    if start > end:
        start, end = end, start
    params = {name: request.GET.get(name, options[0][0]) for name, _, options in filters}
    scope = ReportScope(request)
    if workspace:
        if scope.business_id != workspace.business_id or not scope.stores.filter(pk=workspace.branch_id).exists():
            raise PermissionDenied
        scope.sales = scope.sales.filter(store_id=workspace.branch_id)
        scope.reviewed_reports = True
        if inventory or purchasing:
            scope.warehouses = scope.warehouses.filter(store_id=workspace.branch_id)
            locations = [(str(pk), f"{name} ({code})") for pk, name, code in
                         scope.warehouses.order_by("name", "pk").values_list("pk", "name", "code")]
            selected = request.GET.get("location")
            if selected:
                if selected not in dict(locations):
                    raise PermissionDenied
                scope.warehouses = scope.warehouses.filter(pk=selected)
        if purchasing:
            rows, relation = scope.purchase_rows(slug)
            suppliers = rows.order_by(relation + "__name", relation + "__pk").values_list(
                relation + "__pk", relation + "__name").distinct()
            choices = [("", "All suppliers"), *((str(pk), name) for pk, name in suppliers)]
            supplier = request.GET.get("supplier", "")
            if supplier not in dict(choices):
                raise PermissionDenied
            filters.append(("supplier", "Supplier", choices))
            params["supplier"] = supplier
            rows = rows.filter(warehouse__in=scope.warehouses)
            scope.purchase_records = rows.filter(**{relation + "_id": supplier}) if supplier else rows
    # Default ledger browsing needs only one page. Keep full-set searches,
    # custom sorting and downloads on the shared report path.
    query = request.GET.copy()
    query.pop("export", None)
    query.setdefault("per_page", "25")
    if report.dates:
        query["from"], query["to"] = start.isoformat(), end.isoformat()
    paging = None
    if (slug == "stock-movements" and not velocity and not request.GET.get("export")
            and not query.get("q", "").strip() and query.get("sort", "") in ("", "-1", "1")):
        from .registry import MOVEMENT_HEADERS, ReportData, movement_query, movement_values
        ledger = movement_query(scope, start, end)
        if query.get("sort") == "1":
            ledger = ledger.order_by("created_at", "-pk")
        paging = listing_pagination(request, ledger, params=query)
        data = ReportData(MOVEMENT_HEADERS, movement_values(paging["page_obj"].object_list))
    else:
        data = report.func(scope, start, end, params)
    menu_report = slug == PROFIT and params.get("breakdown") in {"menu", "ingredients", "products"}
    warning = ""
    if not menu_report and scope.business_id is not None and (slug in EXPENSE_SLUGS or slug == PROFIT):
        from apps.expenses.models import Expense
        if Expense.objects.filter(store__in=scope.stores, expense_date__range=(start, end)).exclude(
                category__business_entity_id=scope.business_id).exists():
            warning = ("Incomplete totals. Some expenses in this period have no matching business category. "
                       "Review the category assignments before relying on these figures.")
    matches, columns = table_rows(data, request.GET)
    fmt = request.GET.get("export")
    if fmt in ("csv", "xlsx"):
        stamp = f"{start:%Y%m%d}-{end:%Y%m%d}" if report.dates else f"{today:%Y%m%d}"
        if velocity:
            stamp += "-velocity"
        if kitchen:
            stamp += f"-{params['period']}-{params['target']}min"
        if menu_report:
            stamp += "-" + params["breakdown"]
        if "basis" in params:
            stamp += "-" + params["basis"] + "-date"
        export_rows = [row for row, _ in matches]
        if warning:
            export_rows.append([warning] + [""] * (len(data.headers) - 1))
        return export_response(fmt, f"{slug}-{stamp}", data.headers, export_rows,
                               sheet_title=report.title, format_report=True)
    if paging is None:
        paging = listing_pagination(request, matches, params=query)
    else:
        paging["page_obj"].object_list = matches
    shown = paging["page_obj"].object_list
    rights = {}
    if workspace and slug == "expiring":
        from apps.inventory.lot_removal import access as lot_access
        rights = lot_access(request.user, workspace)
    return render(request, "reports/report.html", {
        "velocity": velocity, "report_warning": warning, "lot_rights": rights,
        **paging, "display_rows": shown, "columns": columns,
        "q": request.GET.get("q", "").strip()[:100], "presets": date_presets(today),
        "locations": locations, "location": request.GET.get("location"),
        "can_export": getattr(request, "report_export", True),
        "report": report, "data": data, "rows": [row for row, _ in shown],
        "date_from": start.isoformat(), "date_to": end.isoformat(), "params": params,
        "query": paging["querystring"],
        "options": [(n, l, c, params[n]) for n, l, c in filters if n != "target" or kitchen],
    })
