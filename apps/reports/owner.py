"""Business owner comparisons within the reviewed profit-and-loss workspace."""
from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta

from django.core.exceptions import PermissionDenied
from django.db.models import Sum
from django.shortcuts import render
from django.utils import timezone

from apps.accounts.business_access import business_administration_role
from apps.core.exporting import export_response
from apps.core.store_reports import PAGES, PROFIT, permitted
from apps.core.utils import day_start, next_day_start, parse_date
from apps.expenses.models import Expense
from apps.inventory.models import StockMovement
from apps.sales.models import SaleItem
from apps.stores.business_workspace import branches
from .registry import ZERO, cost_sources, loss_sources, operating_results
from .scope import business_sales, returns_for

METRICS = ("Net sales", "Gross profit", "Operating expenses", "Net operating profit")


def period_results(business, ids, start, end):
    """Aggregate each source separately to avoid multiplying sales by ingredient or return rows."""
    dates = dict(created_at__gte=day_start(start), created_at__lt=next_day_start(end))
    receipts = business_sales(business, ids)
    sales = receipts.filter(**dates)
    returns = returns_for(receipts).filter(**dates)
    expenses = Expense.objects.filter(store_id__in=ids, expense_date__range=(start, end))
    incomplete = expenses.exclude(category__business_entity_id=business).exists()

    def sums(qs, key, amount):
        return dict(qs.order_by().values(key).annotate(amount_sum=Sum(amount)).values_list(key, "amount_sum"))

    sold = sums(SaleItem.objects.filter(sale__in=sales), "sale__store_id", "net_amount")
    refunded = sums(returns, "sale__store_id", "refund_net")
    spent = sums(expenses.filter(category__business_entity_id=business), "store_id", "amount")
    costs = defaultdict(lambda: ZERO)
    for qs, key, amount in cost_sources(sales, returns):
        for branch, value in sums(qs, key, amount).items():
            costs[branch] += value or ZERO
    for qs, amount in loss_sources(business, ids, start, end):
        if qs.model is StockMovement and qs.filter(unit_cost=None).exists():
            incomplete = True
        for branch, value in sums(qs, "warehouse__store_id", amount).items():
            spent[branch] = spent.get(branch, ZERO) + (value or ZERO)
    return {pk: operating_results(sold.get(pk, ZERO), refunded.get(pk, ZERO), costs[pk], spent.get(pk, ZERO))
            for pk in ids}, incomplete


def comparison(label, value, previous):
    delta = value - previous
    positive = delta < 0 if label == "Operating expenses" else delta > 0
    return dict(label=label, value=value, previous=previous, delta=delta,
                percent=delta * 100 / previous if previous > 0 else None,
                tone="secondary" if not delta else "success" if positive else "danger")


def dashboard(request, workspace, presets):
    actor = request.user
    query = request.GET
    if (business_administration_role(actor, workspace.business_id) != "owner"
            or query.get("dashboard") != "1" or set(query) - {"dashboard", "focus", "from", "to", "export"}):
        raise PermissionDenied
    today = timezone.localdate()
    start = parse_date(query.get("from")) if query.get("from") else today.replace(day=1)
    end = parse_date(query.get("to")) if query.get("to") else today
    if not start or not end or start > end or end.year >= 9999 or (start - date(1000, 1, 1)) <= end - start:
        raise PermissionDenied
    prior_end = start - timedelta(days=1)
    prior_start = prior_end - (end - start)
    accessible = []
    for branch in branches(actor, workspace.business_id):
        if branch.pk == workspace.branch_id or permitted(
                actor, replace(workspace, branch_id=branch.pk), PAGES[PROFIT]):
            accessible.append(branch)
    by_id = {str(b.pk): b for b in accessible}
    active = by_id.get(str(workspace.branch_id))
    focus = query.get("focus", "all")
    if not active or (focus != "all" and focus not in by_id):
        raise PermissionDenied
    selected = [b for b in accessible if b.currency_symbol == active.currency_symbol] if focus == "all" else [by_id[focus]]
    symbol = selected[0].currency_symbol
    can_export = request.report_export and all(
        b.pk == active.pk or permitted(actor, replace(workspace, branch_id=b.pk), PAGES[PROFIT], True)
        for b in selected)
    if "export" in query and not can_export:
        raise PermissionDenied

    ids = [b.pk for b in selected]
    current, missing = period_results(workspace.business_id, ids, start, end)
    previous, prior_missing = period_results(workspace.business_id, ids, prior_start, prior_end)
    cards = [comparison(label, sum(row[i] for row in current.values()), sum(row[i] for row in previous.values()))
             for i, label in enumerate(METRICS)]
    peak = max(abs(row[3]) for row in current.values()) or 1
    rows = [dict(branch=b, current=current[b.pk], previous=previous[b.pk],
                 profit=comparison(METRICS[3], current[b.pk][3], previous[b.pk][3]),
                 width=round(abs(current[b.pk][3]) * 100 / peak)) for b in selected]
    rows.sort(key=lambda row: -row["profit"]["value"])
    warning = ("Incomplete results. Check excluded expense categories and missing stock loss costs."
               if missing or prior_missing else "")
    if "export" in query:
        headers = ["Branch", "Code", "Currency", "From", "To", *METRICS, "Previous from", "Previous to",
                   *["Previous " + label.lower() for label in METRICS], "Operating profit change"]
        values = [[r["branch"].name, r["branch"].code, symbol, start, end, *r["current"],
                   prior_start, prior_end, *r["previous"], r["profit"]["delta"]] for r in rows]
        if warning:
            values.append([warning] + [""] * (len(headers) - 1))
        return export_response(query["export"], f"branch-results-{start}-{end}", headers, values,
                               sheet_title="Branch results", format_report=True)
    return render(request, "reports/owner.html", dict(
        branches=accessible, rows=rows, cards=cards, focus=focus, active=active, symbol=symbol,
        mixed=focus == "all" and len(selected) != len(accessible), can_export=can_export,
        start=start, end=end, prior_start=prior_start, prior_end=prior_end, warning=warning, presets=presets,
    ))
