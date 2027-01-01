"""Historical copies use Transactions permissions independently of POS."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache

from apps.audit_logs import services as audit
from apps.audit_logs.models import AuditLog
from apps.core import store_sales
from apps.core.action_registry import SALES, action_for
from apps.core.authorization_scope import valid_scope_id
from apps.core.combined_authorization import resolve_combined_actions
from apps.core.operational_workspace import require_operational_workspace
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.stores.business_workspace_session import current_workspace
from .models import Sale
from .views import receipt_context

ROUTES = {"sales:receipt_copy": None, "sales:receipt_reprint": "reprint", "sales:invoice_pdf": "invoice_pdf"}


def contracts(*codes):
    return tuple(action_for(SALES, "transactions", code) for code in codes)


def permitted(actor, scope, sale, extra=None):
    codes = ["view", "receipt_view"]
    if sale.cashier_id != actor.pk:
        codes.extend(("view_branch", "receipt_branch"))
    if extra:
        codes.append(extra)
    return store_sales.synchronized("sales:receipt_copy") and resolve_combined_actions(
        actor=actor, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key="sales.transactions", contracts=contracts(*codes),
    ).granted


@login_required
@never_cache
def dispatch(request, pk):
    route = request.resolver_match.view_name
    scope = current_workspace(request.user, request.session)
    if (not store_sales.enabled() or not scope or not scope.branch_id or not valid_scope_id(pk)
            or route not in ROUTES or request.GET or request.FILES):
        raise PermissionDenied
    operation = ROUTES[route]
    if operation:
        if (request.method != "POST" or set(request.POST) - {"csrfmiddlewaretoken", "workspace_revision"}
                or request.POST.getlist("workspace_revision") != [str(scope.revision)]):
            raise PermissionDenied
    elif request.method not in {"GET", "HEAD"}:
        raise PermissionDenied
    with authorized_runtime_transaction(
        actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
        page_key="sales.transactions", contracts=contracts("view", "receipt_view"),
    ):
        if (not store_sales.synchronized(route)
                or require_operational_workspace(request, revision=scope.revision) != scope):
            raise PermissionDenied
        rows = Sale.objects.select_related("store__business_entity", "invoice__series", "customer").filter(
            store_id=scope.branch_id, store__business_entity_id=scope.business_id,
            warehouse__store_id=scope.branch_id,
        ).filter(Q(terminal__isnull=True) | Q(terminal__store_id=scope.branch_id)).filter(
            Q(customer__isnull=True) | Q(customer__business_entity_id=scope.business_id))
        sale = get_object_or_404(rows, pk=pk)
        if not permitted(request.user, scope, sale, operation):
            raise PermissionDenied
        invoice = getattr(sale, "invoice", None)
        if invoice and (invoice.business_entity_id != scope.business_id
                        or invoice.series.business_entity_id != scope.business_id
                        or invoice.series.store_id not in (None, scope.branch_id)
                        or invoice.series.terminal_id not in (None, sale.terminal_id)):
            raise Http404
        if operation == "invoice_pdf" and not invoice:
            raise Http404
        context = receipt_context(sale)
        if any(item.variant.product.business_entity_id != scope.business_id for item in context["items"]):
            raise Http404
        if operation == "invoice_pdf":
            from .invoice_copy import invoice_pdf
            response = invoice_pdf(context)
        if operation:
            audit.record(audit.Action.OTHER, "receipt_copies", request=request, instance=sale,
                         new={"branch_id": scope.branch_id, "business_id": scope.business_id, "operation": operation},
                         message="Invoice PDF generated" if operation == "invoice_pdf" else "Reprint requested")
            if operation == "invoice_pdf":
                return response
        context.update(
            receipt_copy=True, reprinting=operation == "reprint", revision=scope.revision,
            can_reprint=store_sales.synchronized("sales:receipt_reprint")
            and permitted(request.user, scope, sale, "reprint"),
            can_pdf=bool(invoice) and store_sales.synchronized("sales:invoice_pdf")
            and permitted(request.user, scope, sale, "invoice_pdf"),
        )
        if permitted(request.user, scope, sale, "print_history"):
            context["show_history"] = True
            context["copy_history"] = AuditLog.objects.filter(
                module="receipt_copies", record_type=sale._meta.label, record_id=str(pk),
                new_values__business_id=scope.business_id, new_values__branch_id=scope.branch_id,
            ).order_by("-created_at", "-pk").values("created_at", "username", "message")[:20]
        return render(request, "sales/receipt.html", context)
