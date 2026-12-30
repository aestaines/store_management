"""Pass serving choices to purchase planning without trusting browser quantities or prices."""
import json
from urllib.parse import urlencode

from django.core import signing
from django.core.exceptions import PermissionDenied
from django.urls import reverse

from apps.inventory.menu_availability import active_menu
from apps.inventory.serving_plan import calculate
from apps.sales.services import SaleError


def salt(scope, location):
    return f"serving-orders:{scope.revision}:{location.pk}"


def review_url(scope, location, lines):
    # Keep only validated POS choices. Stock, recipes and offers are read again on review and save.
    compact = []
    for line in lines:
        selection = line.get("selection")
        if selection:
            selection = dict(revision=selection["revision"], picks=selection["picks"])
        compact.append(dict(id=line["id"], qty=line["qty"], selection=selection))
    token = signing.dumps(compact, salt=salt(scope, location), compress=True)
    return reverse("purchases:order_create") + "?" + urlencode(
        dict(plan=1, location=location.pk, servings=token))


def shortages(scope, location, token, ctx):
    if not location:
        raise PermissionDenied
    try:
        lines = signing.loads(token, salt=salt(scope, location))
    except signing.BadSignature as exc:
        raise PermissionDenied from exc
    ctx["serving_url"] = reverse("inventory:overview") + "?" + urlencode({
        "menu": 1, "plan": 1, "warehouse": location.pk,
        "line": [json.dumps(line, separators=(",", ":")) for line in lines],
    }, doseq=True)
    ctx["serving_count"] = sum(line["qty"] for line in lines)
    ids = {line["id"] for line in lines}
    variants = active_menu(scope.business_id).select_related("product").in_bulk(ids)
    if len(variants) != len(ids):
        raise SaleError("The menu changed. Review the serving plan again.")
    result = calculate(lines, variants, location, show_cost=False)
    return [dict(pk=row["item"].pk, available=row["available"], demand=row["needed"],
                 order=row["shortage"]) for row in result["rows"] if row["shortage"]]
