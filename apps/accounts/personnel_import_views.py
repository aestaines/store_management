"""Upload and confirm a short-lived, server-side personnel preview."""
import csv
import hashlib
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from django.shortcuts import get_object_or_404
from openpyxl import Workbook
from .models import PersonnelImportHistory
from .staff_access import _authorized_entity
import secrets
import time

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from .business_permission_service import has_business_permission
from .personnel_forms import personnel_manageable_entities
from .personnel_import import COLUMNS, parse_upload, safe_export_cell
from .personnel_import_service import preview_personnel, import_personnel

SESSION_KEY = "personnel_import_preview"


@login_required
@require_http_methods(["GET", "POST"])
def manage(request):
    entities = [entity for entity in personnel_manageable_entities(request.user)
                if has_business_permission(request.user, entity, "staff_access.manage")]
    if not entities:
        raise PermissionDenied
    context = {"entities": entities}
    if request.method == "POST":
        try:
            action = request.POST.get("action")
            if action == "preview":
                request.session.pop(SESSION_KEY, None)
                entity = next((e for e in entities if str(e.pk) == request.POST.get("business")), None)
                if entity is None:
                    raise PermissionDenied
                if "file" not in request.FILES:
                    raise ValidationError("Choose an import file.")
                rows = parse_upload(request.FILES["file"])
                results = preview_personnel(actor=request.user, business_entity=entity, rows=rows)
                token = secrets.token_urlsafe(24)
                request.session[SESSION_KEY] = {"actor": request.user.pk, "entity": entity.pk,
                    "rows": rows, "filename": request.FILES["file"].name[:255], "token": token, "expires": time.time() + 900}
                context.update(results=results, token=token, entity=entity, preview=True)
            elif action == "confirm":
                pending = request.session.get(SESSION_KEY)
                if not pending or pending["actor"] != request.user.pk or pending["expires"] < time.time() or not secrets.compare_digest(pending["token"], request.POST.get("token", "")):
                    raise ValidationError("Preview expired or invalid. Upload the file again.")
                entity = next((e for e in entities if e.pk == pending["entity"]), None)
                if entity is None:
                    raise PermissionDenied
                request.session.pop(SESSION_KEY, None)
                with transaction.atomic():
                    _authorized_entity(request.user, entity)
                    _authorized_entity(request.user, entity, "staff_access.manage")
                    digest = hashlib.sha256(pending["token"].encode()).hexdigest()
                    if PersonnelImportHistory.objects.filter(confirmation_digest=digest).exists():
                        raise ValidationError("This preview has already been imported.")
                    results = import_personnel(actor=request.user, business_entity=entity, rows=pending["rows"])
                    rejected_rows = [result for result in results if not result["valid"]]
                    receipt = PersonnelImportHistory.objects.create(
                        actor=request.user, business_entity=entity, filename=pending["filename"],
                        created_count=len(results) - len(rejected_rows), rejected_count=len(rejected_rows),
                        rejected_rows=rejected_rows, correction_expires_at=timezone.now() + timedelta(days=7),
                        confirmation_digest=digest)
                context.update(results=results, entity=entity, completed=True, receipt=receipt)
            else:
                raise ValidationError("Unknown import action.")
        except ValidationError as exc:
            context["errors"] = exc.messages
    if "results" in context:
        context["valid_count"] = sum(result["valid"] for result in context["results"])
        context["invalid_count"] = len(context["results"]) - context["valid_count"]
    response = render(request, "accounts/personnel_import.html", context)
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_http_methods(["GET"])
def template(request):
    if not any(has_business_permission(request.user, e, "staff_access.manage") for e in personnel_manageable_entities(request.user)):
        raise PermissionDenied
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="personnel-template.csv"'
    csv.writer(response).writerow(COLUMNS)
    return response


def _history_scope(actor):
    ids = [e.pk for e in personnel_manageable_entities(actor)
           if has_business_permission(actor, e, "staff_access.manage")]
    if not ids:
        raise PermissionDenied
    return PersonnelImportHistory.objects.filter(business_entity_id__in=ids)


@login_required
@require_http_methods(["GET"])
def history(request):
    from django.core.paginator import Paginator
    records = _history_scope(request.user).select_related("actor", "business_entity").defer("rejected_rows")
    response = render(request, "accounts/personnel_import_history.html",
                      {"page_obj": Paginator(records, 25).get_page(request.GET.get("page")), "now": timezone.now()})
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
@require_http_methods(["GET"])
def rejected(request, pk):
    data = get_object_or_404(_history_scope(request.user), pk=pk, correction_expires_at__gt=timezone.now())
    headers = (*COLUMNS, "original_row", "error_code", "error_notes", "suggested_action", "admin_notes")
    rows = [headers]
    for result in data.rejected_rows:
        row = result["row"]
        rows.append([safe_export_cell(row[k]) for k in COLUMNS] + [row["original_row"], "VALIDATION", safe_export_cell("; ".join(result["errors"])), "Correct the reported values and upload again.", ""])
    if request.GET.get("format") == "xlsx":
        book = Workbook()
        for row in rows:
            book.active.append(row)
        response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = 'attachment; filename="personnel-rejected.xlsx"'
        book.save(response)
    else:
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="personnel-rejected.csv"'
        csv.writer(response).writerows(rows)
    response["Cache-Control"] = "private, no-store"
    return response
