"""Dependencies for retiring master data. Security revocation is always independent."""
from django.apps import apps
from django.contrib import messages
from django.db.models import Case, CharField, Exists, OuterRef, Value, When, PROTECT, RESTRICT
from django.utils import timezone


def rules(model, deleting=False):
    key = model._meta.label_lower
    pending = ("draft", "pending", "approved", "partial")
    checks = {
        "organization.jobposition": [
            ("organization.PersonnelPositionAssignment", "position", {"ended_at": None}, "Transfer current personnel before deactivating this position.")],
        "organization.organizationunit": [
            ("organization.PersonnelPositionAssignment", "unit", {"ended_at": None}, "Transfer current personnel first."),
            ("organization.OrganizationUnit", "parent", {"is_active": True}, "Move or deactivate active child units first.")],
        "organization.organizationunittype": [
            ("organization.OrganizationUnit", "unit_type", {"is_active": True}, "Deactivate or reclassify active units first.")],
        "stores.businessentity": [
            ("stores.Store", "business_entity", {"is_active": True}, "Deactivate active branches first."),
            ("accounts.BusinessEntityStaffMembership", "business_entity", {"is_active": True}, "Resolve active personnel assignments first."),
            ("core.BusinessSubscription", "business", {"is_active": True}, "End the active subscription first.")],
        "stores.store": [
            ("stores.Warehouse", "store", {"is_active": True}, "Deactivate active locations first."),
            ("stores.POSTerminal", "store", {"is_active": True}, "Deactivate terminals first."),
            ("accounts.UserStoreAssignment", "store", {"is_active": True}, "Reassign active personnel first."),
            ("sales.SuspendedSale", "store", {}, "Resolve held sales first.")],
        "stores.posterminal": [
            ("stores.POSTerminalLease", "terminal", {"expires_at__gt": timezone.now()}, "Release the terminal first."),
            ("sales.InvoiceSeries", "terminal", {"status": "active"}, "Resolve active invoice series first.")],
        "customers.customer": [("sales.SuspendedSale", "customer", {}, "Resolve held sales first.")],
        "suppliers.supplier": [("purchases.PurchaseOrder", "supplier", {"status__in": pending}, "Resolve open purchase orders first.")],
        "catalog.category": [("catalog.Subcategory", "category", {"is_active": True}, "Reassign active subcategories first.")],
        "catalog.product": [
            ("catalog.ProductVariant", "product", {"is_active": True, "is_default": False}, "Deactivate additional variants first."),
            ("promotions.Promotion", "products", {"is_active": True, "ends_on__gte": timezone.localdate()}, "Remove the product from active or scheduled promotions first.")],
    }.get(key, [])
    if key in {"stores.businessentity", "stores.store", "stores.posterminal"}:
        field = {"stores.businessentity": "business_entity", "stores.store": "store", "stores.posterminal": "terminal"}[key]
        checks.append(("stores.RegulatoryApproval", field, {"is_active": True}, "Resolve active regulatory approvals first."))
        if key != "stores.posterminal":
            checks.append(("sales.InvoiceSeries", field, {"status": "active"}, "Resolve active invoice series first."))
    if key == "suppliers.supplier":
        from apps.purchases.selectors import annotate_supplier_balance
        yield annotate_supplier_balance(model.objects.all()).exclude(balance=0), "pk", "Settle the supplier balance first."
    if key == "promotions.promotion" and deleting:
        checks.append(("sales.SaleItem", "promotion", {}, "Keep promotions used on sales for transaction history."))
    if key in {"catalog.category", "catalog.subcategory", "catalog.brand", "catalog.unitofmeasurement"}:
        fields = ("base_unit", "purchase_unit", "selling_unit") if key.endswith("unitofmeasurement") else (model._meta.model_name,)
        checks.extend(("catalog.Product", f, {"is_active": True}, "Reassign active products first.") for f in fields)
        if key.endswith("unitofmeasurement"):
            checks.append(("catalog.RecipeIngredient", "measure_unit", {}, "Change the unit in linked recipes first."))
            checks.extend(("catalog.UnitConversion", f, {}, "Remove unit conversions first.") for f in ("from_unit", "to_unit"))
    if key in {"stores.store", "stores.warehouse", "catalog.product", "catalog.productvariant"}:
        path = {"stores.store": "warehouse__store", "stores.warehouse": "warehouse",
                "catalog.product": "variant__product", "catalog.productvariant": "variant"}[key]
        checks.extend([
            ("inventory.StockLevel", path, {}, "Transfer or reconcile remaining stock first."),
            ("inventory.StockReservation", path, {}, "Release stock reservations first.")])
        if key.startswith("stores."):
            checks.extend([
                ("inventory.StockCount", path, {"status": "open"}, "Finish open stock counts first."),
                ("purchases.PurchaseOrder", path, {"status__in": pending}, "Resolve open purchase orders first.")])
        else:
            checks.append(("catalog.RecipeIngredient", path, {}, "Remove this ingredient from recipes first."))
            checks.append(("inventory.StockCountItem", path, {"count__status": "open"}, "Finish open stock counts first."))
            checks.append(("purchases.PurchaseOrderItem", path, {"purchase_order__status__in": pending}, "Resolve open purchase orders first."))
    for name, field, filters, reason in checks:
        rows = apps.get_model(name).objects.filter(**filters)
        if name == "inventory.StockLevel":
            rows = rows.exclude(quantity=0)
        yield rows, field, reason
    if deleting:
        for relation in model._meta.get_fields(include_hidden=True):
            if not relation.auto_created or relation.concrete or not (relation.one_to_many or relation.one_to_one):
                continue
            if key.startswith(("stores.", "customers.", "suppliers.")) or relation.on_delete in (PROTECT, RESTRICT):
                yield relation.related_model.objects.all(), relation.field.name, "This record is referenced by other records. Keep its history."


def annotate_usage(rows, deleting=False):
    cases = [When(Exists(q.filter(**{field: OuterRef("pk")})), then=Value(reason))
             for q, field, reason in rules(rows.model, deleting)]
    if rows.model._meta.label_lower == "stores.warehouse":
        cases.insert(0, When(is_default=True, then=Value("Choose another default warehouse first.")))
    if not cases:
        return rows
    name = "delete_reason" if deleting else "usage_reason"
    return rows.annotate(**{name: Case(*cases, default=Value(""), output_field=CharField())})


def reason(obj, deleting=False):
    if not obj or not obj.pk or (not deleting and not getattr(obj, "is_active", False)):
        return ""
    name = "delete_reason" if deleting else "usage_reason"
    if hasattr(obj, name):
        return getattr(obj, name)
    rows = annotate_usage(type(obj).objects.filter(pk=obj.pk), deleting)
    return rows.values_list(name, flat=True).first() if name in rows.query.annotations else ""


def blocked(request, obj, deleting=False):
    message = reason(obj, deleting)
    if message:
        messages.error(request, message)
    return bool(message)
