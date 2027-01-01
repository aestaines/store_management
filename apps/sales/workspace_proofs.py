"""Private payment evidence and independent review in the selected branch."""
from hashlib import sha256
from io import BytesIO

from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.cache import add_never_cache_headers
from PIL import Image

from apps.audit_logs import services as audit
from apps.audit_logs.models import AuditLog
from apps.core.action_registry import SALES, action_for
from apps.core.authorization_scope import valid_scope_id
from apps.core.combined_authorization import resolve_combined_actions
from apps.core.operational_workspace import require_operational_workspace
from apps.core.route_action_registry import action_for_route
from apps.core.runtime_authorization import authorized_runtime_transaction
from apps.core.store_sales import synchronized, visible
from apps.stores.business_workspace_session import current_workspace
from .models import PaymentProof

PAGE = "sales.payment_verification"
DETAIL = "sales:payment_proof_detail"
IMAGE = "sales:payment_proof_image"
BASE = (action_for(SALES, "payment_proofs", "view"), action_for(SALES, "payment_proofs", "view_image"))


def dispatch_proof(request, route, args, kwargs):
    scope = current_workspace(request.user, request.session)
    contract = action_for_route(route, request.method)
    post = request.method == "POST"
    if (not scope or not scope.branch_id or not contract or args or set(kwargs) != {"pk"}
            or not valid_scope_id(kwargs["pk"]) or request.GET or not request.resolver_match
            or request.resolver_match.view_name != route):
        raise PermissionDenied
    if post and (request.POST.getlist("workspace_revision") != [scope.revision]
                 or set(request.POST) - {"csrfmiddlewaretoken", "workspace_revision", "snapshot", "reason"}
                 or any(len(request.POST.getlist(k)) != 1 for k in request.POST)):
        raise PermissionDenied
    with authorized_runtime_transaction(
        actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id, page_key=PAGE,
        contracts=BASE + ((contract,) if post else ()),
    ):
        if (not all(synchronized(name) for name in {DETAIL, IMAGE, route})
                or require_operational_workspace(request, revision=scope.revision) != scope):
            raise PermissionDenied
        wide = visible(request.user, scope, "sales:payment_proof_list", branch_wide=True)
        rows = PaymentProof.objects.filter(
            store_id=scope.branch_id, store__business_entity_id=scope.business_id,
            payment__sale__store_id=scope.branch_id, payment__sale__warehouse__store_id=scope.branch_id,
        ).filter(Q(payment__sale__terminal__isnull=True) | Q(payment__sale__terminal__store_id=scope.branch_id)
                 ).select_related("payment__sale")
        if not wide:
            rows = rows.filter(uploaded_by=request.user)
        if post:
            rows = rows.select_for_update()
        proof = get_object_or_404(rows, pk=kwargs["pk"])
        independent = (wide and proof.uploaded_by_id and proof.payment.sale.cashier_id
                       and request.user.pk not in {proof.uploaded_by_id, proof.payment.sale.cashier_id})
        if post and (not independent or proof.status != PaymentProof.Status.PENDING):
            raise PermissionDenied
        data, mime = evidence(proof)
        if route == IMAGE:
            if not data:
                raise Http404
            response = HttpResponse(data, content_type=mime)
            response["X-Content-Type-Options"] = "nosniff"
            response["Content-Disposition"] = "inline"
            response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        else:
            response = review(request, scope, proof, independent, data, contract.action)
        add_never_cache_headers(response)
        return response


def evidence(proof):
    from .views import validate_payment_proof_image
    if not proof.image:
        return None, None
    try:
        with proof.image.open("rb") as stream:
            data = stream.read(getattr(settings, "UPLOAD_MAX_BYTES", 5 * 1024 * 1024) + 1)
        validate_payment_proof_image(ContentFile(data))
        with Image.open(BytesIO(data)) as image:
            return data, Image.MIME[image.format]
    except (OSError, ValueError, KeyError):
        return None, None


def review(request, scope, proof, independent, data, action):
    payment = proof.payment
    matched = (payment.amount == proof.amount and payment.method == proof.method
               and payment.reference == proof.reference)
    snapshot = signing.Signer(salt="sales.payment.review").sign_object([
        request.user.pk, scope.revision, proof.pk, proof.updated_at.isoformat(),
        payment.pk, payment.sale_id, str(payment.amount), payment.method,
        sha256(payment.reference.encode()).hexdigest(), sha256(data or b"").hexdigest(),
    ])
    if request.method == "POST":
        if request.POST.get("snapshot") != snapshot:
            raise PermissionDenied
        reject = action == "reject"
        reason = request.POST.get("reason", "").strip()
        if reject and not 0 < len(reason) <= 255:
            messages.error(request, "Enter a rejection reason of up to 255 characters.")
            return redirect(DETAIL, pk=proof.pk)
        if not reject and (action != "approve" or not data or not matched):
            raise PermissionDenied
        proof.status = PaymentProof.Status.REJECTED if reject else PaymentProof.Status.VERIFIED
        proof.save(update_fields=["status", "updated_at"])
        change = {"status": proof.status}
        if reject:
            change["rejection_reason"] = reason
        audit.record(audit.Action.UPDATE, "sales", request=request, instance=proof,
                     old={"status": PaymentProof.Status.PENDING}, new=change,
                     message=f"Payment proof #{proof.pk} {proof.status}")
        messages.success(request, f"Payment proof {proof.status}.")
        return redirect(DETAIL, pk=proof.pk)

    def can(code):
        route = "sales:payment_proof_" + code
        return (independent and proof.status == PaymentProof.Status.PENDING and synchronized(route)
                and resolve_combined_actions(
                    actor=request.user, business_id=scope.business_id, branch_id=scope.branch_id,
                    page_key=PAGE, contracts=BASE + (action_for_route(route, "POST"),),
                ).granted)

    decision = None
    if proof.status != PaymentProof.Status.PENDING:
        decision = AuditLog.objects.filter(module="sales", record_type=proof._meta.label,
                                           record_id=str(proof.pk), new_values__status=proof.status).first()
    return render(request, "sales/workspace_proof.html", {
        "proof": proof, "payment": payment, "matched": matched, "has_image": bool(data),
        "revision": scope.revision, "snapshot": snapshot, "decision": decision,
        "can_approve": bool(data) and matched and can("approve"), "can_reject": can("reject"),
    })
