import datetime as dt

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone

from apps.core.store_reports import EXPENSE_SLUGS, INVENTORY_SLUGS, PROFIT, PURCHASE_SOURCES, access
from apps.purchases.models import PurchaseOrder
from apps.core.exporting import export_response
from apps.core.utils import parse_date

from .scope import ReportScope
from .registry import BY_SLUG, REPORTS, allowed

ANY_REPORT = ("accounts.view_reports", "accounts.view_financial_reports", "accounts.manage_purchases")


@access(*ANY_REPORT)
def index(request):
    visible = getattr(request, "report_slugs", None)
    if visible is None:
        ReportScope(request)
    groups = {}
    for report in REPORTS:
        if (report.slug in visible if visible is not None else allowed(request.user, report)):
            groups.setdefault(report.group, []).append(report)
    return render(request, "reports/index.html", {"groups": groups})


@access(*ANY_REPORT)
def report_view(request, slug):
    report = BY_SLUG.get(slug)
    if report is None:
        raise Http404("Unknown report")
    workspace = getattr(request, "report_workspace", None)
    if workspace is None and not allowed(request.user, report):
        raise PermissionDenied
    today = timezone.localdate()
    start = parse_date(request.GET.get("from", "")) or today.replace(day=1)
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
        accepted = {"export", *options}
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
    data = report.func(scope, start, end, params)
    menu_report = slug == PROFIT and params.get("breakdown") in {"menu", "ingredients"}
    warning = ""
    if not menu_report and scope.business_id is not None and (slug in EXPENSE_SLUGS or slug == PROFIT):
        from apps.expenses.models import Expense
        if Expense.objects.filter(store__in=scope.stores, expense_date__range=(start, end)).exclude(
                category__business_entity_id=scope.business_id).exists():
            warning = ("Incomplete totals. Some expenses in this period have no matching business category. "
                       "Review the category assignments before relying on these figures.")
    fmt = request.GET.get("export")
    if fmt in ("csv", "xlsx"):
        stamp = f"{start:%Y%m%d}-{end:%Y%m%d}" if report.dates else f"{today:%Y%m%d}"
        if kitchen:
            stamp += f"-{params['period']}-{params['target']}min"
        if menu_report:
            stamp += "-" + params["breakdown"]
        if "basis" in params:
            stamp += "-" + params["basis"] + "-date"
        if warning:
            data.rows.append([warning] + [""] * (len(data.headers) - 1))
        return export_response(fmt, f"{slug}-{stamp}", data.headers, data.rows, sheet_title=report.title)
    shown = data.rows[:1000]
    rights = {}
    if workspace and slug == "expiring":
        from apps.inventory.lot_removal import access as lot_access
        rights = lot_access(request.user, workspace)
    return render(request, "reports/report.html", {
        "report_warning": warning, "lot_rights": rights,
        "display_rows": zip(shown, data.level_ids if rights else [None] * len(shown)),
        "locations": locations, "location": request.GET.get("location"),
        "can_export": getattr(request, "report_export", True),
        "report": report, "data": data, "rows": shown, "truncated": len(data.rows) > len(shown),
        "date_from": start.isoformat(), "date_to": end.isoformat(), "params": params,
        "query": request.GET.urlencode(),
        "options": [(n, l, c, params[n]) for n, l, c in filters if n != "target" or kitchen],
    })
