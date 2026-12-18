"""Upload and confirm a short-lived, server-side personnel preview."""
import csv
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
                    "rows": rows, "token": token, "expires": time.time() + 900}
                context.update(results=results, token=token, entity=entity, preview=True)
            elif action == "confirm":
                pending = request.session.get(SESSION_KEY)
                if not pending or pending["actor"] != request.user.pk or pending["expires"] < time.time() or not secrets.compare_digest(pending["token"], request.POST.get("token", "")):
                    raise ValidationError("Preview expired or invalid. Upload the file again.")
                entity = next((e for e in entities if e.pk == pending["entity"]), None)
                if entity is None:
                    raise PermissionDenied
                request.session.pop(SESSION_KEY, None)
                results = import_personnel(actor=request.user, business_entity=entity, rows=pending["rows"])
                context.update(results=results, entity=entity, completed=True)
                request.session["personnel_import_rejections"] = {"actor": request.user.pk,
                    "entity": entity.pk, "expires": time.time() + 900,
                    "results": [result for result in results if not result["valid"]]}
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


@login_required
@require_http_methods(["GET"])
def rejected(request):
    data = request.session.get("personnel_import_rejections")
    if not data or data["actor"] != request.user.pk or data["expires"] < time.time():
        raise PermissionDenied
    if not any(e.pk == data["entity"] and has_business_permission(request.user, e, "staff_access.manage") for e in personnel_manageable_entities(request.user)):
        raise PermissionDenied
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="personnel-rejected.csv"'
    response["Cache-Control"] = "private, no-store"
    writer = csv.writer(response)
    writer.writerow((*COLUMNS, "original_row", "error_notes", "admin_notes"))
    for result in data["results"]:
        row = result["row"]
        writer.writerow([safe_export_cell(row[k]) for k in COLUMNS] + [row["original_row"], safe_export_cell("; ".join(result["errors"])), ""])
    return response
