import datetime as dt

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone

from apps.core.decorators import access_any
from apps.core.exporting import export_response
from apps.core.utils import parse_date

from .scope import ReportScope
from .registry import BY_SLUG, REPORTS, allowed

ANY_REPORT = ("accounts.view_reports", "accounts.view_financial_reports", "accounts.manage_purchases")


@access_any(*ANY_REPORT)
def index(request):
    ReportScope(request)
    groups = {}
    for report in REPORTS:
        if allowed(request.user, report):
            groups.setdefault(report.group, []).append(report)
    return render(request, "reports/index.html", {"groups": groups})


@access_any(*ANY_REPORT)
def report_view(request, slug):
    report = BY_SLUG.get(slug)
    if report is None:
        raise Http404("Unknown report")
    if not allowed(request.user, report):
        raise PermissionDenied
    today = timezone.localdate()
    start = parse_date(request.GET.get("from", "")) or today.replace(day=1)
    end = parse_date(request.GET.get("to", "")) or today
    if start > end:
        start, end = end, start
    params = {name: request.GET.get(name, options[0][0]) for name, _, options in report.options}
    data = report.func(ReportScope(request), start, end, params)
    fmt = request.GET.get("export")
    if fmt in ("csv", "xlsx"):
        stamp = f"{start:%Y%m%d}-{end:%Y%m%d}" if report.dates else f"{today:%Y%m%d}"
        return export_response(fmt, f"{slug}-{stamp}", data.headers, data.rows, sheet_title=report.title)
    shown = data.rows[:1000]
    return render(request, "reports/report.html", {
        "report": report, "data": data, "rows": shown, "truncated": len(data.rows) > len(shown),
        "date_from": start.isoformat(), "date_to": end.isoformat(), "params": params,
        "query": request.GET.urlencode(),
        "options": [(n, l, c, params[n]) for n, l, c in report.options],
    })
