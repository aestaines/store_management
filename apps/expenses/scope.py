"""Limit existing expense permissions to the validated business workspace."""
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils.cache import add_never_cache_headers

from apps.core.entitlements import module_status
from apps.core.scope import scope_store
from apps.stores.business_workspace_entry import applies_to
from apps.stores.business_workspace_session import current_workspace
from apps.stores.workspace import current

from .models import DEFAULT_CATEGORIES, Expense, ExpenseCategory


def expense_workspace(view):
    @wraps(view)
    def guarded(request, *args, **kwargs):
        if not applies_to(request.user):
            return view(request, *args, **kwargs)
        scope = current_workspace(request.user, request.session)
        branch = current(request)
        if not scope or not branch or branch.pk != scope.branch_id or branch.business_entity_id != scope.business_id:
            raise PermissionDenied
        if not module_status(business_id=scope.business_id, branch_id=scope.branch_id,
                             operator_id=request.user.pk, key="aes.retail.expenses").ready:
            raise PermissionDenied
        if request.method == "POST":
            if request.POST.getlist("workspace_revision") != [scope.revision]:
                raise PermissionDenied("Workspace changed. Reopen the expense.")
            if "store" in request.POST and request.POST.getlist("store") != [str(scope.branch_id)]:
                raise PermissionDenied
        request.expense_branch = branch
        request.expense_revision = scope.revision
        response = view(request, *args, **kwargs)
        add_never_cache_headers(response)
        return response
    return guarded


def expenses(request):
    branch = getattr(request, "expense_branch", None)
    if branch is None:
        return scope_store(Expense.objects.all(), request.user, "store")
    return Expense.objects.filter(store=branch)


def available_categories(branch):
    rows = ExpenseCategory.objects.all()
    if branch is None:
        return rows
    # Definitions predate tenant ownership. Only standard categories and
    # definitions already used by this business can be selected.
    used = Expense.objects.filter(store__business_entity_id=branch.business_entity_id)
    return rows.filter(Q(name__in=DEFAULT_CATEGORIES) | Q(pk__in=used.values("category_id")))
