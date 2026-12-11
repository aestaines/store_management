from django.db.models import Q
from django.shortcuts import get_object_or_404, render

from apps.core.decorators import access_required
from apps.core.utils import day_start, next_day_start, paginate, parse_date

from .models import AuditLog


@access_required("accounts.view_audit_logs")
def log_list(request):
    qs = AuditLog.objects.select_related("user")
    q = request.GET.get("q", "").strip()
    module = request.GET.get("module", "")
    action = request.GET.get("action", "")
    start = parse_date(request.GET.get("from", ""))
    end = parse_date(request.GET.get("to", ""))
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(record_repr__icontains=q) | Q(message__icontains=q))
    if module:
        qs = qs.filter(module=module)
    if action:
        qs = qs.filter(action=action)
    if start:
        qs = qs.filter(created_at__gte=day_start(start))
    if end:
        qs = qs.filter(created_at__lt=next_day_start(end))
    page_obj, querystring = paginate(request, qs, per_page=30)
    return render(request, "audit_logs/log_list.html", {
        "page_obj": page_obj, "querystring": querystring,
        "modules": AuditLog.objects.order_by().values_list("module", flat=True).distinct(),
        "actions": AuditLog.Action.choices,
        "q": q, "module": module, "action": action,
        "start": request.GET.get("from", ""), "end": request.GET.get("to", ""),
    })


@access_required("accounts.view_audit_logs")
def log_detail(request, pk):
    entry = get_object_or_404(AuditLog.objects.select_related("user"), pk=pk)
    old, new = entry.old_values or {}, entry.new_values or {}
    rows = [{"field": k, "old": old.get(k, ""), "new": new.get(k, "")} for k in sorted(set(old) | set(new))]
    return render(request, "audit_logs/log_detail.html", {"entry": entry, "rows": rows})
