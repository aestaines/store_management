"""Branch-scoped stock adjustment requests and immutable submitted line snapshots."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.audit_logs import services as audit
from apps.core.payment_files import payment_image
from apps.core.store_inventory import adjustment_allowed
from apps.core.utils import listing_pagination
from . import services
from .models import StockAdjustment, StockMovement

State = StockAdjustment.Status
FIELDS = ("variant", "action", "quantity", "batch_number", "expiry_date", "note")


def branch_records(workspace):
    return StockAdjustment.objects.filter(
        branch_id=workspace.branch_id, branch__business_entity_id=workspace.business_id,
        warehouse__store_id=workspace.branch_id,
    ).defer("photo")


def alerts(user, workspace):
    review = adjustment_allowed(user, workspace, "approve")
    own = adjustment_allowed(user, workspace, "request")
    rows = branch_records(workspace)
    return {
        "review_count": rows.filter(status=State.PENDING).exclude(creator=user).count() if review else 0,
        "decision_count": rows.filter(creator=user, status__in=[State.APPROVED, State.REJECTED],
                                      acknowledged=False).count() if own else 0,
    }


def history_url():
    return reverse("inventory:adjust") + "?mode=history"


def snapshot(rows):
    result = []
    for row in rows:
        data = row.cleaned_data
        item = data["variant"]
        product = item.product
        line = {k: str(data[k] or "") for k in FIELDS if k != "variant"}
        line.update(variant=item.pk, sku=item.sku, name=item.display_name, unit=product.base_unit.abbreviation,
                    unit_id=product.base_unit_id, expiry=product.requires_expiry, batch=product.requires_batches)
        if getattr(row, "target", None):
            line["target"] = row.target
            line["batch_number"] = row.target["number"]
            line["expiry_date"] = row.target["expiry"]
        result.append(line)
    return result


def form_data(doc):
    data = {"rows-TOTAL_FORMS": str(len(doc.lines)), "rows-INITIAL_FORMS": "0"}
    for i, line in enumerate(doc.lines):
        data.update({f"rows-{i}-{k}": str(line[k]) for k in FIELDS})
    return data


def record(request, doc, previous):
    doc.save()
    audit.record(audit.Action.INVENTORY, "inventory", request=request, instance=doc,
                 old={"status": previous}, new={"status": doc.status, "reference": doc.reference,
                 "warehouse": doc.warehouse_id, "items": len(doc.lines), "remarks": doc.remarks},
                 message=f"{doc.reference} · {doc.get_status_display()}")


@transaction.atomic
def save(request, workspace, header, rows, key, requesting):
    from .adjustments import post
    intent = request.POST.get("intent")
    if requesting and intent not in ("draft", "submit"):
        raise PermissionDenied
    location = get_object_or_404(header.fields["warehouse"].queryset.select_for_update(), pk=request.POST["warehouse"])
    if StockMovement.objects.filter(reference_type="stock_adjustment", reference_id=key).exists():
        raise services.StockError("This adjustment was already posted. Open a new form.")
    version = request.POST.get("draft_version")
    if requesting and version:
        doc = get_object_or_404(branch_records(workspace).select_for_update(), key=key, creator=request.user)
        if doc.status != State.DRAFT or version != doc.updated_at.isoformat():
            raise services.StockError("This draft changed. Reopen it from history.")
    else:
        if StockAdjustment.objects.filter(key=key).exists():
            raise services.StockError("This form was already saved. Check adjustment history.")
        doc = StockAdjustment(key=key, branch_id=workspace.branch_id, creator=request.user)
    previous = doc.status
    doc.warehouse = location
    doc.lines = snapshot(rows)
    doc.search_text = " ".join(f"{x['sku']} {x['name']} {x['batch_number']} {x['note']}" for x in doc.lines)
    if requesting:
        doc.status = State.DRAFT if intent == "draft" else State.PENDING
        if doc.status == State.PENDING:
            doc.submitted_at = timezone.now()
        if request.FILES.get("evidence") and doc.lines[0].get("target", {}).get("kind") == "waste":
            upload = request.FILES["evidence"]
            if upload.size > 5 * 1024 * 1024:
                raise services.StockError("Choose a PDF of at most 5 MB.")
            content = upload.read()
            if not content.startswith(b"%PDF-") or b"%%EOF" not in content[-1024:]:
                raise services.StockError("Choose a valid PDF attachment.")
            doc.evidence = content
        if request.FILES.get("photo"):
            try:
                doc.photo = payment_image(request.FILES["photo"])
            except ValidationError as exc:
                raise services.StockError("Choose a valid JPEG, PNG or WebP photo up to 5 MB and 16 MP.") from exc
    else:
        doc.status = State.DIRECT
        post(request, location, rows, key)
    record(request, doc, previous)
    return doc


@transaction.atomic
def decide(request, workspace, header):
    from .adjustments import Lines, post
    action = request.POST["decision"]
    doc = get_object_or_404(branch_records(workspace).select_for_update(), key=request.POST.get("key"))
    previous = doc.status
    mine = doc.creator_id == request.user.pk
    if action == "acknowledge":
        if not mine or previous not in (State.APPROVED, State.REJECTED):
            raise PermissionDenied
        doc.acknowledged = True
        doc.save(update_fields=["acknowledged"])
        return "Decision marked as read."
    if request.POST.get("version") != doc.updated_at.isoformat():
        raise services.StockError("This adjustment changed. Review its current status.")
    if action == "cancel" and mine and previous in (State.DRAFT, State.PENDING):
        doc.status = State.CANCELLED
    elif action == "submit" and mine and previous == State.DRAFT:
        doc.status = State.PENDING
        doc.submitted_at = timezone.now()
    elif action in ("approve", "reject") and not mine and previous == State.PENDING:
        doc.remarks = request.POST.get("remarks", "").strip()
        if len(doc.remarks) > 500 or (action == "reject" and not doc.remarks):
            raise services.StockError("Enter a rejection reason. Remarks can contain up to 500 characters.")
        doc.status = State.APPROVED if action == "approve" else State.REJECTED
        doc.reviewer = request.user
    else:
        raise PermissionDenied
    if action in ("approve", "submit"):
        location = header.fields["warehouse"].queryset.select_for_update().filter(pk=doc.warehouse_id).first()
        items = header.fields["variant"].queryset.select_related("product__base_unit", "product__category")
        if doc.lines and doc.lines[0].get("target", {}).get("kind") == "waste":
            from . import wastage
            if action != "approve" or len(doc.lines) != 1:
                raise PermissionDenied
            wastage.approve(location, items, doc, request.user)
        else:
            rows = Lines(form_data(doc), prefix="rows", form_kwargs={"items": items})
            for row, saved in zip(rows, doc.lines):
                row.target = saved.get("target")
            if not location or not rows.is_valid() or snapshot(rows) != doc.lines:
                raise services.StockError("Warehouse or product details changed. Check the items and create a new request.")
            if action == "approve":
                post(request, location, rows, doc.key)
    record(request, doc, previous)
    return f"Adjustment updated. {doc.get_status_display()}."


def history(request, workspace, header):
    if request.method == "POST":
        try:
            if request.POST.get("decision") == "add_reason" and "waste" in request.GET:
                from .wastage import add_reason
                return add_reason(request, workspace)
            messages.success(request, decide(request, workspace, header))
        except services.StockError as exc:
            messages.error(request, str(exc))
        return redirect(history_url())
    rights = {code: adjustment_allowed(request.user, workspace, code)
              for code in ("direct", "approve", "request", "view")}
    rows = branch_records(workspace).select_related("creator", "reviewer", "warehouse")
    if rights["view"] or rights["approve"]:
        rows = rows.filter(~Q(status=State.DRAFT) | Q(creator=request.user))
    else:
        rows = rows.filter(creator=request.user)
    if "evidence" in request.GET:
        doc = get_object_or_404(rows.filter(evidence__isnull=False), key=request.GET["evidence"])
        return HttpResponse(doc.evidence, content_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="{doc.reference}.pdf"', "X-Content-Type-Options": "nosniff"})
    if "photo" in request.GET:
        doc = get_object_or_404(rows.filter(photo__isnull=False), key=request.GET["photo"])
        return HttpResponse(doc.photo, content_type="image/jpeg")
    q = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "")
    if status in State.values:
        rows = rows.filter(status=status)
    if request.GET.get("queue") == "review":
        rows = rows.filter(status=State.PENDING).exclude(creator=request.user)
    elif request.GET.get("queue") == "unread":
        rows = rows.filter(creator=request.user, status__in=[State.APPROVED, State.REJECTED], acknowledged=False)
    if q:
        rows = rows.filter(Q(search_text__icontains=q) | Q(creator__username__icontains=q) |
                           Q(warehouse__name__icontains=q) | Q(key__istartswith=q.upper().removeprefix("ADJ-")))
    if "waste" in request.GET:
        from . import wastage
        return wastage.monitor(request, rows, rights)
    page = listing_pagination(request, rows.defer("photo", "evidence").annotate(has_photo=Q(photo__isnull=False), has_pdf=Q(evidence__isnull=False)))
    return render(request, "inventory/adjustment_history.html", {
        **page, "rights": rights, "statuses": State.choices, "workspace": workspace, "q": q, "status": status,
    })
