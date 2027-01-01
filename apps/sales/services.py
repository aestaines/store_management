"""Checkout, held sales and returns. All money is Decimal and all totals are computed on the server."""
import uuid
from datetime import date
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

from apps.sales.bnpc import apply_bnpc_discount
from apps.promotions.services import get_best_promotion
from apps.sales.bnpc import calculate_bnpc_discount, get_bnpc_usage

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F
from django.db.models.functions import Greatest
from django.utils import timezone

from apps.stores.models import POSTerminal, POSTerminalLease

from apps.audit_logs import services as audit
from apps.catalog.services import ConversionError, conversion_factor
from apps.customers.models import Customer
from apps.inventory import services as stock
from apps.inventory.models import StockMovement, StockReservation
from apps.inventory.services import InsufficientStock, StockError, q3

from . import invoice_allocation, recipes
from .models import (
    Payment,
    PaymentProof,
    Sale,
    KitchenTicket,
    SaleItem,
    SaleItemAllocation,
    SaleReturn,
    SaleReturnItem,
    SuspendedSale,
)

Action = audit.Action
CENT = Decimal("0.01")
PAYMENT_METHODS = dict(Payment.Method.choices)


class SaleError(Exception):
    """A problem with the sale that the cashier can fix (shown as-is)."""


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def unit_price(variant, price_type):
    if price_type == Sale.PriceType.WHOLESALE and variant.wholesale_price > 0:
        return variant.wholesale_price
    return variant.selling_price


# ------------------------------------------------------------------ pricing
def _discount_amount(subtotal, discount_type, discount_value):
    value = Decimal(discount_value or 0)
    if not discount_type or value <= 0:
        return Decimal("0.00")
    if discount_type == "percent":
        if value > 100:
            raise SaleError("A percentage discount cannot be more than 100%.")
        return money(subtotal * value / 100)
    if discount_type == "amount":
        if value > subtotal:
            raise SaleError("The discount cannot be more than the sale total.")
        return money(value)
    raise SaleError("Unknown discount type.")



def _lock_customer(store, customer):
    customer = Customer.objects.select_for_update().filter(
        pk=customer.pk, business_entity_id=store.business_entity_id,
    ).first()
    if customer is None:
        raise SaleError("The selected customer was not found.")
    if not customer.is_active:
        raise SaleError("This customer is inactive.")
    return customer


def menu_selection(product, selection):
    from apps.catalog.menu import revision
    groups = product.menu_groups
    if not groups and selection is None:
        return (), Decimal("0"), ""
    if (not groups or not product.made_to_order or not isinstance(selection, dict)
            or selection.get("revision") != revision(groups)):
        raise SaleError(f"Remove and re-add {product.name} to review current choices.")
    picks = selection.get("picks")
    note = selection.get("note", "")
    if (not isinstance(picks, list) or len(picks) != len(groups)
            or not isinstance(note, str) or len(note) > 120 or not note.isprintable()):
        raise SaleError("Invalid product choices or instructions.")
    extra = Decimal("0")
    labels = []
    for group, indexes in zip(groups, picks):
        choices = group["choices"]
        if (not isinstance(indexes, list) or len(indexes) > len(choices)
                or any(type(i) is not int or not 0 <= i < len(choices) for i in indexes)
                or sorted(set(indexes)) != indexes
                or (group["mode"] == "one" and len(indexes) != 1)):
            raise SaleError(f"Review your choices for {group['name']}.")
        if indexes:
            labels.append(group["name"] + ": " + ", ".join(choices[i]["name"] for i in indexes))
            extra += sum(Decimal(choices[i]["price"]) for i in indexes)
    if note.strip():
        labels.append("Note: " + note.strip())
    return (tuple(map(tuple, picks)), note.strip()), extra, " · ".join(labels)


def merge_lines(lines):
    merged = {}
    for line in lines:
        variant = line["variant"]
        selection = line.get("selection")
        identity, extra, description = menu_selection(variant.product, selection)
        if selection is not None:
            selection = dict(revision=selection["revision"], note=selection.get("note", "").strip(),
                             picks=selection["picks"])
        package = line.get("package")
        key = (variant.pk, identity, package)
        if package and key in merged:
            raise SaleError("This package is already in the cart.")
        if key not in merged:
            merged[key] = dict(variant=variant, package=package, quantity=Decimal("0"), extra=extra,
                               customization=description, selection=selection)
        merged[key]["quantity"] += Decimal(line["quantity"])
    return merged


def prepare_lines(store, lines, price_type, discount_type, discount_value, customer=None, *, standing=False):
    """Calculate line pricing, compare eligible discounts, and calculate totals."""
    if not lines:
        raise SaleError("The cart is empty.")

    if price_type not in dict(Sale.PriceType.choices):
        raise SaleError("Unknown price type.")

    merged = merge_lines(lines)

    prepared = []

    for line in merged.values():
        variant = line["variant"]
        product = variant.product

        if product.tax_type not in {"vat", "zero", "exempt"}:
            raise SaleError(
                f"{product.name} has an invalid tax classification. "
                "Please correct the product tax setting before completing this sale."
            )

        if not variant.is_active or not product.is_active:
            raise SaleError(f"{variant.display_name} is not available for sale.")

        unit = product.unit_for_sale
        if variant.measure_mode:
            from apps.catalog.scales import validate_mode
            try:
                validate_mode(product, variant.measure_mode)
            except ValueError as exc:
                raise SaleError(str(exc)) from exc
            if line["quantity"] != q3(line["quantity"]):
                raise SaleError("Use up to three decimal places for measured items.")
        qty = q3(line["quantity"])

        if qty <= 0:
            raise SaleError(
                f"Quantity for {variant.display_name} must be greater than zero."
            )

        if not unit.allow_decimal and qty != qty.to_integral_value():
            raise SaleError(
                f"{variant.display_name} is sold by the {unit.name.lower()} "
                "and cannot be split."
            )

        try:
            factor = conversion_factor(unit, product.base_unit, product)
        except ConversionError as exc:
            raise SaleError(str(exc))

        price = unit_price(variant, price_type) + line["extra"]

        prepared.append({
            "package": line["package"],
            "customization": line["customization"],
            "selection": line["selection"],
            "variant": variant,
            "product": product,
            "unit": unit,
            "quantity": qty,
            "factor": factor,
            "base_qty": q3(qty * factor),
            "price": price,
            "gross": money(price * qty),
        })

    subtotal = sum(
        (p["gross"] for p in prepared),
        Decimal("0.00"),
    )

    if subtotal <= 0:
        raise SaleError("The sale total must be more than zero.")

    # Allocate the cashier's manual discount proportionally.
    manual_discount_total = _discount_amount(
        subtotal,
        discount_type,
        discount_value,
    )

    remaining_manual = manual_discount_total

    for index, p in enumerate(prepared):
        if index == len(prepared) - 1:
            share = remaining_manual
        else:
            share = min(
                money(manual_discount_total * p["gross"] / subtotal),
                remaining_manual,
            )

        p["manual_discount_candidate"] = share
        remaining_manual -= share

    # Track the remaining BNPC allowance locally.
    # Only reduce this amount when BNPC actually wins a line.
    bnpc_remaining = Decimal("0.00")

    if customer is not None and price_type == Sale.PriceType.RETAIL:
        usage = get_bnpc_usage(customer)
        if usage:
            bnpc_remaining = usage["remaining_discount"]

    # Compare promotion, BNPC, and manual discount for each line.
    for p in prepared:
        variant = p["variant"]
        product = p["product"]
        qty = p["quantity"]
        gross = p["gross"]

        
        # Promotion candidate: retail sales only.
        promotion_result = None

        if price_type == Sale.PriceType.RETAIL:
            promotion_result = get_best_promotion(
                variant=variant,
                store=store,
                unit_price=p["price"],
            )

        promotion_candidate = Decimal("0.00")
        promotion_obj = None

        if promotion_result:
            promotion_obj = promotion_result["promotion"]
            promotion_candidate = min(
                money(promotion_result["discount"] * qty),
                gross,
            )


        # BNPC candidate: retail price only, never wholesale price.
        bnpc_candidate = Decimal("0.00")
        bnpc_qualified_amount = Decimal("0.00")

        if (
            customer is not None
            and price_type == Sale.PriceType.RETAIL
            and bnpc_remaining > 0
            and product.is_bnpc_5_eligible
        ):
            regular_retail_price = unit_price(
                variant,
                Sale.PriceType.RETAIL,
            )

            bnpc_qualified_amount = money(regular_retail_price * qty)

            bnpc_candidate = calculate_bnpc_discount(
                customer=customer,
                product=product,
                qualified_purchase_amount=bnpc_qualified_amount,
            )

            bnpc_candidate = min(
                bnpc_candidate,
                bnpc_remaining,
                gross,
            )

        manual_candidate = p["manual_discount_candidate"]

        # Determine the winning discount.
        # Ties favor promotion, then manual discount, then BNPC.
        best_discount = max(
            promotion_candidate,
            manual_candidate,
            bnpc_candidate,
        )

        if best_discount <= 0:
            winner = None
            winning_discount = Decimal("0.00")

        elif (
            promotion_candidate > 0
            and promotion_candidate >= bnpc_candidate
            and promotion_candidate >= manual_candidate
        ):
            winner = "promotion"
            winning_discount = promotion_candidate

        elif manual_candidate > 0 and manual_candidate >= bnpc_candidate:
            winner = "manual"
            winning_discount = manual_candidate

        else:
            winner = "bnpc"
            winning_discount = bnpc_candidate
            
            

        if standing and customer and price_type == Sale.PriceType.RETAIL:
            if not 0 <= customer.discount_percent <= 100:
                raise SaleError("Invalid customer discount.")
            customer_candidate = money(gross * customer.discount_percent / 100)
            if customer_candidate > winning_discount:
                winner = "customer"
                winning_discount = customer_candidate

        promotion_discount = (
            winning_discount if winner == "promotion"
            else Decimal("0.00")
        )
        manual_discount = (
            winning_discount if winner == "manual"
            else Decimal("0.00")
        )
        bnpc_discount = (
            winning_discount if winner == "bnpc"
            else Decimal("0.00")
        )

        # BNPC allowance is only reserved when BNPC wins.
        if winner == "bnpc" and bnpc_discount > 0:
            bnpc_remaining -= bnpc_discount
        else:
            bnpc_qualified_amount = Decimal("0.00")

        p.update({
            "promotion": promotion_obj if winner == "promotion" else None,
            "promotion_name": (
                promotion_obj.name
                if winner == "promotion" and promotion_obj
                else ""
            ),
            "promotion_discount_amount": promotion_discount,
            "manual_discount_amount": manual_discount,
            "bnpc_discount_amount": bnpc_discount,
            "bnpc_qualified_purchase_amount": bnpc_qualified_amount,

            "customer_discount_amount": winning_discount if winner == "customer" else Decimal("0.00"),
            "senior_discount_amount": Decimal("0.00"),
            "pwd_discount_amount": Decimal("0.00"),

            "discount": winning_discount,
        })

    # Calculate tax after the winning discount.
    rate = Decimal(store.vat_rate) / 100

    for p in prepared:
        after = p["gross"] - p["discount"]

        if p["product"].tax_type == "vat" and rate > 0:
            if store.prices_include_tax:
                tax = money(after - after / (1 + rate))
                net = after - tax
                line_total = after
            else:
                tax = money(after * rate)
                net = after
                line_total = after + tax
        else:
            tax = Decimal("0.00")
            net = after
            line_total = after

        p.update(
            tax=tax,
            net=net,
            line_total=line_total,
        )

    totals = {
        "subtotal": subtotal,
        "discount_total": sum(
            (p["discount"] for p in prepared),
            Decimal("0.00"),
        ),
        "promotion_discount_total": sum(
            (p["promotion_discount_amount"] for p in prepared),
            Decimal("0.00"),
        ),
        "manual_discount_total": sum(
            (p["manual_discount_amount"] for p in prepared),
            Decimal("0.00"),
        ),
        "bnpc_discount_total": sum(
            (p["bnpc_discount_amount"] for p in prepared),
            Decimal("0.00"),
        ),
        "customer_discount_total": sum((p["customer_discount_amount"] for p in prepared), Decimal("0.00")),
        "senior_discount_total": Decimal("0.00"),
        "pwd_discount_total": Decimal("0.00"),
        "tax_total": sum(
            (p["tax"] for p in prepared),
            Decimal("0.00"),
        ),
        "total": sum(
            (p["line_total"] for p in prepared),
            Decimal("0.00"),
        ),
    }

    return prepared, totals


def settle_payments(total, payments):
    """Validate (possibly split) payments. Returns (payment rows, cash tendered, change)."""
    if not payments:
        raise SaleError("Enter a payment.")
    cash, others = Decimal("0"), []
    for p in payments:
        method = p.get("method")
        if method not in PAYMENT_METHODS:
            raise SaleError("Choose a valid payment method.")
        try:
            amount = money(p.get("amount") or 0)
        except Exception:
            raise SaleError("Payment amounts must be numbers.")
        if amount <= 0:
            raise SaleError("Each payment must be more than zero.")
        if method == "cash":
            cash += amount
        else:
            # others.append({"method": method, "amount": amount, "reference": str(p.get("reference", ""))[:80]})
            others.append({
                "method": method,
                "amount": amount,
                "reference": str(p.get("reference", ""))[:80],
                "payment_key": p.get("payment_key"),
            })
    other_total = sum((o["amount"] for o in others), Decimal("0"))
    if other_total > total:
        raise SaleError("The card / e-wallet / bank payments are more than the total.")
    cash_due = total - other_total
    if cash_due == 0 and cash > 0:
        raise SaleError("The other payments already cover the total. Remove the cash payment.")
    if cash < cash_due:
        raise SaleError(f"Payment is short by {cash_due - cash:,.2f}.")
    rows = []
    if cash_due > 0:
        rows.append({"method": "cash", "amount": cash_due, "tendered": cash, "reference": ""})
    rows.extend(others)
    return rows, cash, cash - cash_due

DIGITAL_PAYMENT_METHODS = {
    Payment.Method.GCASH,
    Payment.Method.MAYA,
    Payment.Method.BANK,
}


def validate_checkout_payment_proofs(
    *,
    store,
    user,
    checkout_key,
    payment_rows,
):
    """
    Validate uploaded proofs for digital payments.

    Returns a mapping of payment_key to PaymentProof.
    """
    require_proof = store.require_digital_payment_proof
    linked_proofs = {}
    used_payment_keys = set()

    for row in payment_rows:
        if row["method"] not in DIGITAL_PAYMENT_METHODS:
            continue

        raw_key = row.get("payment_key")

        if not raw_key:
            if require_proof:
                raise SaleError(
                    f"A payment screenshot is required for "
                    f"{PAYMENT_METHODS[row['method']]}."
                )
            continue

        try:
            payment_key = (
                raw_key
                if hasattr(raw_key, "hex")
                else uuid.UUID(str(raw_key))
            )
        except (ValueError, TypeError, AttributeError):
            raise SaleError("Invalid digital payment key.")

        if payment_key in used_payment_keys:
            raise SaleError("Each digital payment must have its own payment key.")

        used_payment_keys.add(payment_key)

        proof = (
            PaymentProof.objects.select_for_update()
            .filter(
                checkout_key=checkout_key,
                payment_key=payment_key,
            )
            .first()
        )

        if proof is None:
            if require_proof:
                raise SaleError(
                    f"Please upload the payment screenshot for "
                    f"{PAYMENT_METHODS[row['method']]}."
                )
            continue

        if (
            proof.store_id != store.pk
            or proof.uploaded_by_id != user.pk
            or proof.payment_id is not None
            or proof.status != PaymentProof.Status.PENDING
        ):
            raise SaleError(
                "The uploaded payment screenshot is unavailable or cannot be used."
            )

        if (
            proof.method != row["method"]
            or proof.amount != row["amount"]
            or proof.reference != row["reference"]
        ):
            raise SaleError(
                "The payment details do not match the uploaded screenshot."
            )

        linked_proofs[payment_key] = proof

    return linked_proofs
# ------------------------------------------------------------------ checkout
def _existing_sale(key, user, store, credit_due_on=None, customer=None):
    existing = Sale.objects.filter(idempotency_key=key).first()
    if existing and (existing.store_id != store.pk or existing.cashier_id != user.pk):
        raise SaleError("This checkout key cannot be reused.")
    if existing:
        credit = getattr(existing, "credit_receivable", None)
        if (credit is not None) != (credit_due_on is not None) or (
                credit and (credit.due_on != credit_due_on or
                            credit.customer_id != getattr(customer, "pk", None))):
            raise SaleError("This checkout key was used for a different payment arrangement.")
    return existing


def checkout(*, user, store, warehouse, lines, payments, idempotency_key, customer=None, price_type="retail",
             discount_type="", discount_value=0, hold_id=None, can_discount=True, request=None,
             terminal=None, terminal_session_key=None, terminal_token=None, credit_due_on=None):
    """Create a sale. Returns (sale, created). Sending the same key twice never charges twice."""
    if credit_due_on is not None:
        if not settings.ERP_POS_CREDIT_ENABLED or not getattr(request, "pos_credit_authorized", False):
            raise SaleError("Customer credit is unavailable.")
        try:
            if not isinstance(credit_due_on, str) or len(credit_due_on) != 10:
                raise ValueError
            credit_due_on = date.fromisoformat(credit_due_on)
        except (TypeError, ValueError):
            raise SaleError("Choose an agreed payment due date.") from None
        if not customer or not customer.is_active or payments or hold_id or not terminal:
            raise SaleError("Credit requires a registered customer, a new cart, and no payment.")
    existing = _existing_sale(idempotency_key, user, store, credit_due_on, customer)
    if existing:
        return existing, False
    if credit_due_on is not None and credit_due_on < timezone.localdate():
        raise SaleError("The agreed payment due date cannot be in the past.")
    try:
        with transaction.atomic():
            issuer = None
            if store.business_entity_id in settings.ERP_INVOICE_BUSINESS_IDS:
                issuer = invoice_allocation.lock_issuer(store, terminal)
                existing = _existing_sale(idempotency_key, user, store, credit_due_on, customer)
                if existing:
                    return existing, False
            sale, created = _create_sale(
                user=user, store=store, warehouse=warehouse, lines=lines, payments=payments,
                idempotency_key=idempotency_key, customer=customer, price_type=price_type,
                discount_type=discount_type, discount_value=discount_value, hold_id=hold_id,
                can_discount=can_discount, request=request, terminal=terminal,
                terminal_session_key=terminal_session_key, terminal_token=terminal_token, credit_due_on=credit_due_on,
            )
            if issuer and created:
                invoice_allocation.allocate(issuer, sale)
    except invoice_allocation.AllocationError as exc:
        raise SaleError(str(exc)) from exc
    except IntegrityError:
        existing = _existing_sale(idempotency_key, user, store, credit_due_on, customer)
        if existing:
            return existing, False
        raise
    return sale, created


def _allowed_hold(request, hold, store):
    if not hasattr(request, "pos_options"):
        return not hold.customer_id
    from apps.core.store_pos import held_filter
    return SuspendedSale.objects.filter(held_filter(request.pos_options, store.business_entity_id),
                                        pk=hold.pk, store=store).exists()


def _lock_fulfillment(lines):
    """Serialize first sale/hold with catalog conversions, even without stock rows."""
    from apps.catalog.models import Product
    expected = {line["variant"].product_id: (line["variant"].product.made_to_order, line["variant"].product.menu_groups)
                for line in lines}
    current = {p.pk: (p.made_to_order, p.menu_groups) for p in
               Product.objects.select_for_update().filter(pk__in=expected).order_by("pk").only("made_to_order", "menu_groups")}
    if current != expected:
        raise SaleError("Product fulfillment changed. Refresh the cart and try again.")


def _create_sale(*, user, store, warehouse, lines, payments, idempotency_key, customer, price_type, discount_type,
                 discount_value, hold_id, can_discount, request, terminal=None,
                 terminal_session_key=None, terminal_token=None, credit_due_on=None):
    if terminal is not None:
        # Revalidate and lock the terminal lease inside the checkout transaction.
        # This closes the gap between the API-level lease check and sale creation.
        terminal = POSTerminal.objects.select_for_update().filter(
            pk=terminal.pk,
            store=store,
            is_active=True,
            store__is_active=True,
        ).first()
        if terminal is None:
            raise SaleError("Your selected POS terminal is unavailable. Please reconnect.")

        lease = POSTerminalLease.objects.select_for_update().filter(terminal=terminal).first()
        if (
            lease is None
            or lease.expires_at <= timezone.now()
            or lease.user_id != user.pk
            or not terminal_session_key
            or lease.session_key != terminal_session_key
            or not terminal_token
            or str(lease.token) != str(terminal_token)
        ):
            raise SaleError("Your POS terminal session has expired. Please select an available terminal.")

    from .shifts import checkout_shift
    shift = checkout_shift(store, terminal, user, request)
    _lock_fulfillment(lines)
    # A concurrent retry may have waited here while the original checkout
    # consumed the last unit, completed a kiosk order or released a held cart.
    existing = _existing_sale(idempotency_key, user, store, credit_due_on, customer)
    if existing:
        return existing, False
    from .kiosk import checkout_order
    dining, kiosk_order = checkout_order(
        getattr(request, "dining_request", {}), lines, warehouse, price_type, hold_id,
        terminal=terminal, lease_token=terminal_token)
    if credit_due_on is not None and kiosk_order:
        raise SaleError("Kiosk orders cannot use customer credit.")
    if warehouse.store_id != store.pk or not warehouse.is_active:
        raise SaleError("This sales location is not available.")
    
    if customer is not None:
        customer = _lock_customer(store, customer)
    
    discount_value = Decimal(discount_value or 0)
    if discount_value > 0 and not can_discount:
        raise SaleError("You are not allowed to give discounts.")
    prepared, totals = prepare_lines(
        store,
        lines,
        price_type,
        discount_type,
        discount_value,
        customer=customer, standing=hasattr(request, "pos_options"),
    )

    # Lock the suspended sale, if this checkout is completing a hold.
    hold = None
    if hold_id:
        hold = SuspendedSale.objects.select_for_update().filter(
            pk=hold_id,
            store=store,
        ).first()

        if hasattr(request, "operational_access") and (
                "resume_sale" not in request.operational_access or not hold or hold.cashier_id != user.pk
                or hold.warehouse_id != warehouse.pk or not _allowed_hold(request, hold, store)):
            raise SaleError("This held sale is unavailable.")

        if hasattr(request, "pos_revision") and request.hold_version != hold.updated_at.isoformat():
            raise SaleError("This cart changed. Resume the latest version before checkout.")

    if kiosk_order:
        # The locked order matches the exact cart. Failed payments roll this deletion back.
        StockReservation.objects.filter(warehouse=warehouse, reference_type="kiosk",
                                        reference_id=str(kiosk_order.pk)).delete()
    variants, _ = recipes.plan_stock(prepared, warehouse, store, exclude_hold=hold.pk if hold else None)

    # Only validate payments after stock availability is confirmed.
    if credit_due_on is not None:
        if totals["total"] <= 0:
            raise SaleError("A credit sale must have a positive total.")
        from apps.customers.credit import check_sale, CreditError
        try:
            check_sale(customer, store, totals["total"], credit_due_on)
        except CreditError as exc:
            raise SaleError(str(exc)) from exc
        rows, tendered, change = [], Decimal("0.00"), Decimal("0.00")
    else:
        rows, tendered, change = settle_payments(totals["total"], payments)
    payment_proofs = validate_checkout_payment_proofs(
        store=store,
        user=user,
        checkout_key=idempotency_key,
        payment_rows=rows,
    )
    # Record BNPC usage only for lines where BNPC won.
    # The surrounding checkout transaction rolls this back if checkout fails.
    for p in prepared:
        if p["bnpc_discount_amount"] <= 0:
            continue

        result = apply_bnpc_discount(
            customer=customer,
            product=p["product"],
            qualified_purchase_amount=p["bnpc_qualified_purchase_amount"],
        )

        if result["discount"] != p["bnpc_discount_amount"]:
            raise SaleError(
                "BNPC allowance changed during checkout. Please try again."
            )
            
    hold = None
    if hold_id:
        hold = SuspendedSale.objects.select_for_update().filter(pk=hold_id, store=store).first()

    sale = Sale.objects.create(
        dining=dining,
        shift=shift, store=store, terminal=terminal, warehouse=warehouse, cashier=user, customer=customer, price_type=price_type,
        prices_include_tax=store.prices_include_tax,
        
        subtotal=totals["subtotal"],
        discount_type=(
            discount_type if totals["manual_discount_total"] > 0 else ""
        ),
        discount_value=(
            discount_value if totals["manual_discount_total"] > 0
            else Decimal("0.00")
        ),
        discount_total=totals["discount_total"],
        promotion_discount_total=totals["promotion_discount_total"],
        customer_discount_total=totals["customer_discount_total"],
        senior_discount_total=totals["senior_discount_total"],
        pwd_discount_total=totals["pwd_discount_total"],
        bnpc_discount_total=totals["bnpc_discount_total"],
        manual_discount_total=totals["manual_discount_total"],
        tax_total=totals["tax_total"],
        
        total=totals["total"], amount_tendered=tendered, change_given=change, idempotency_key=idempotency_key)
    sale.number = f"{store.code}-{sale.pk:08d}"

    for p in prepared:
        variant = p["variant"]

        package = None
        if p["package"]:
            from .weighing import WeighedPackage, check_package, release
            package = WeighedPackage.objects.select_for_update().filter(
                code=p["package"], warehouse=warehouse, variant=variant).first()
            try:
                base = check_package(package, warehouse, variant, lock=True)
            except ValueError as exc:
                raise SaleError(str(exc)) from exc
            if package.kg != p["quantity"] or base != p["base_qty"] or (not package.current_price and package.rate != p["price"]):
                raise SaleError("Package weight or price changed. Reweigh at the counter.")
            try:
                release(package)
            except ValueError as exc:
                raise SaleError(str(exc)) from exc
            plan = [(package.batch, base)]
        else:
            plan = [] if variant.product.made_to_order else stock.allocate(
                variant, warehouse, p["base_qty"], allow_negative=store.allow_negative_stock,
            )
            
        item = SaleItem.objects.create(
            needs_preparation=variant.product.made_to_order,
            customization=p["customization"],
            sale=sale, variant=variant, product_name=variant.display_name, sku=variant.sku, unit=p["unit"].abbreviation,
            quantity=p["quantity"], base_per_unit=p["factor"], unit_price=p["price"],
            unit_cost=recipes.cost_per_base(p, variants),
            
            gross_amount=p["gross"],
            discount_amount=p["discount"],

            promotion=p["promotion"],
            promotion_name=p["promotion_name"],
            promotion_discount_amount=p["promotion_discount_amount"],

            customer_discount_amount=p["customer_discount_amount"],
            senior_discount_amount=p["senior_discount_amount"],
            pwd_discount_amount=p["pwd_discount_amount"],

            bnpc_discount_amount=p["bnpc_discount_amount"],
            manual_discount_amount=p["manual_discount_amount"],

            net_amount=p["net"],
            tax_type=p["product"].tax_type,
            tax_rate=(store.vat_rate if p["product"].tax_type == "vat" else Decimal("0.00")),
            tax_amount=p["tax"],
            line_total=p["line_total"],
            )
        
        if package:
            package.sale_item = item
            package.save(update_fields=["sale_item"])
        recipes.consume(p, variants, item, sale, warehouse, user)
        for batch, part in plan:
            stock.post_movement(warehouse=warehouse, variant=variant, quantity=-part,
                                movement_type=StockMovement.Type.POS_SALE, batch=batch, unit_cost=variant.cost_price,
                                user=user, reference_type="sale", reference_id=sale.pk, reference_label=sale.number)
            SaleItemAllocation.objects.create(item=item, batch=batch, base_quantity=part)

    for row in rows:
        payment_data = {
            key: value
            for key, value in row.items()
            if key != "payment_key"
        }

        payment = Payment.objects.create(
            sale=sale,
            **payment_data,
        )

        payment_key = row.get("payment_key")

        if payment_key:
            proof = payment_proofs.get(uuid.UUID(str(payment_key)))

            if proof:
                proof.payment = payment
                proof.save(update_fields=["payment"])

    per_point = Decimal(store.loyalty_amount_per_point or 0)
    if customer is not None and per_point > 0 and credit_due_on is None:
        points = int((sale.total / per_point).to_integral_value(rounding=ROUND_FLOOR))
        if points > 0:
            Customer.objects.filter(pk=customer.pk).update(loyalty_points=F("loyalty_points") + points)
            sale.loyalty_points_earned = points
    sale.save()
    if credit_due_on is not None:
        from apps.obligations.models import Receivable
        if Receivable.objects.filter(customer=customer, reference__iexact=sale.number).exists():
            raise SaleError("A receivable already uses this sale reference.")
        Receivable.objects.create(sale=sale, store=store, customer=customer, reference=sale.number,
                                  issued_on=timezone.localdate(), due_on=credit_due_on, amount=sale.total,
                                  note="POS credit sale", actor=user)

    if hold:
        StockReservation.objects.filter(reference_type="hold", reference_id=str(hold.pk)).delete()
        hold.delete()
    audit.record(Action.SALE, "sales", request=request, user=user, instance=sale,
                 new={"total": sale.total, "items": len(prepared), "payments": [r["method"] for r in rows],
                      "credit_due_on": str(credit_due_on) if credit_due_on else None},
                 message=f"Sale {sale.number} completed ({sale.total:,.2f})")
    if kiosk_order:
        kiosk_order.sale = sale
        kiosk_order.claim_terminal = kiosk_order.claim_lease = kiosk_order.claim_token = kiosk_order.claim_until = None
        kiosk_order.save(update_fields=["sale", "claim_terminal", "claim_lease", "claim_token", "claim_until"])
    if any(p["product"].made_to_order for p in prepared):
        KitchenTicket.objects.create(sale=sale)
    return sale, True


# ------------------------------------------------------------------ held (suspended) sales
def hold_sale(*, user, store, warehouse, lines, customer=None, label="", price_type="retail", discount_type="",
              discount_value=0, hold=None, request=None, terminal=None):
    """Park a cart and reserve its stock. Pass `hold` to update an existing held sale."""
    if not lines:
        raise SaleError("The cart is empty.")
    with transaction.atomic():
        from .shifts import checkout_shift
        shift = checkout_shift(store, terminal, user, request)
        _lock_fulfillment(lines)
        if customer is not None:
            customer = _lock_customer(store, customer)
        if hold is not None:
            hold = SuspendedSale.objects.select_for_update().filter(pk=hold.pk).first()
            if not hold or (hasattr(request, "operational_access") and (
                    "resume_sale" not in request.operational_access or hold.cashier_id != user.pk
                    or hold.store_id != store.pk or hold.warehouse_id != warehouse.pk or not _allowed_hold(request, hold, store))):
                raise SaleError("This held sale is unavailable.")
            if hasattr(request, "pos_revision") and request.hold_version != hold.updated_at.isoformat():
                raise SaleError("This cart changed. Resume the latest version before updating.")
            StockReservation.objects.filter(reference_type="hold", reference_id=str(hold.pk)).delete()
        merged = merge_lines(lines)
        for line in merged.values():
            v = line["variant"]
            unit = v.product.unit_for_sale
            try:
                base = q3(line["quantity"] * conversion_factor(unit, v.product.base_unit, v.product))
            except ConversionError as exc:
                raise SaleError(str(exc))
            if base <= 0:
                raise SaleError("Quantities must be greater than zero.")
            line["base_qty"] = base
        variants, required = recipes.plan_stock(merged.values(), warehouse, store)
        cart = [{"variant_id": row["variant"].pk, "quantity": str(row["quantity"]),
                 **({"package": row["package"]} if row["package"] else {}),
                 **({"selection": row["selection"]} if row["selection"] else {})}
                for row in merged.values()]
        data = dict(store=store, warehouse=warehouse, shift=shift, cashier=user, customer=customer, label=label[:80],
                    price_type=price_type, discount_type=discount_type, discount_value=Decimal(discount_value or 0), cart=cart)
        if hold is None:
            hold = SuspendedSale.objects.create(**data)
        else:
            for k, v in data.items():
                setattr(hold, k, v)
            hold.save()
        StockReservation.objects.bulk_create([
            StockReservation(warehouse=warehouse, variant=variants[key], quantity=qty, reference_type="hold", reference_id=str(hold.pk))
            for key, qty in required.items()])
    return hold


def discard_hold(hold):
    with transaction.atomic():
        StockReservation.objects.filter(reference_type="hold", reference_id=str(hold.pk)).delete()
        hold.delete()


# ------------------------------------------------------------------ returns and refunds
def process_return(*, sale, user, items, reason, refund_method, request=None):
    """Return all or part of a sale. `items`: dicts of sale_item_id, quantity, condition, restock."""
    if refund_method not in dict(SaleReturn.RefundMethod.choices):
        raise SaleError("Choose a refund method.")
    if not reason.strip():
        raise SaleError("Enter the reason for the return.")
    with transaction.atomic():
        sale = Sale.objects.select_for_update().select_related("store", "warehouse", "warehouse__store", "customer").get(pk=sale.pk)
        if hasattr(sale, "credit_receivable"):
            raise SaleError("Credit-sale returns require the receivable adjustment workflow. No refund was recorded.")
        sale_items = {i.pk: i for i in sale.items.select_for_update().select_related("variant", "variant__product")}
        ret = SaleReturn.objects.create(sale=sale, reason=reason[:255], refund_method=refund_method, created_by=user)
        ret.number = f"RET-{sale.store.code}-{ret.pk:07d}"
        refund = net_sum = tax_sum = Decimal("0")
        lines = 0
        for entry in items:
            qty = q3(entry["quantity"])
            if qty == 0:
                continue
            item = sale_items.get(entry["sale_item_id"])
            if item is None:
                raise SaleError("A returned item does not belong to this sale.")
            remaining = item.quantity - item.returned_quantity
            if qty < 0:
                raise SaleError("Return quantities cannot be negative.")
            if qty > remaining:
                raise SaleError(f"{item.product_name}: only {remaining.normalize():f} {item.unit} can still be returned "
                                f"({item.returned_quantity.normalize():f} already returned).")
            if qty == remaining:
                amount, net, tax = (item.line_total - item.refunded_total, item.net_amount - item.refunded_net,
                                    item.tax_amount - item.refunded_tax)
            else:
                ratio = qty / item.quantity
                amount, net = money(item.line_total * ratio), money(item.net_amount * ratio)
                tax = amount - net
            condition = entry.get("condition") or SaleReturnItem.Condition.RESELLABLE
            if condition not in dict(SaleReturnItem.Condition.choices):
                raise SaleError("Choose the condition of the returned goods.")
            restock = bool(entry.get("restock")) and condition == SaleReturnItem.Condition.RESELLABLE
            base_qty = q3(qty * item.base_per_unit)
            if item.variant.product.made_to_order:
                restock = False
            else:
                _give_back(sale, item, base_qty, restock, ret, user)
            item.returned_quantity += qty
            item.refunded_total += amount
            item.refunded_net += net
            item.refunded_tax += tax
            item.save(update_fields=["returned_quantity", "refunded_total", "refunded_net", "refunded_tax"])
            SaleReturnItem.objects.create(sale_return=ret, sale_item=item, quantity=qty, condition=condition,
                                          restocked_base_quantity=base_qty if restock else 0, refund_amount=amount,
                                          net_amount=net, tax_amount=tax)
            refund, net_sum, tax_sum, lines = refund + amount, net_sum + net, tax_sum + tax, lines + 1
        if not lines:
            raise SaleError("Enter a quantity to return on at least one line.")
        ret.refund_amount, ret.refund_net, ret.refund_tax = refund, net_sum, tax_sum
        ret.save()
        if sale.customer_id and sale.loyalty_points_earned and sale.total > 0:
            back = int(Decimal(sale.loyalty_points_earned) * refund / sale.total)
            back = min(back, sale.loyalty_points_earned - sale.loyalty_points_reversed)
            if back > 0:
                Customer.objects.filter(pk=sale.customer_id).update(loyalty_points=Greatest(F("loyalty_points") - back, 0))
                sale.loyalty_points_reversed += back
        fully = all(i.returned_quantity >= i.quantity for i in sale_items.values())
        KitchenTicket.objects.filter(sale=sale, claimed_at=None).update(version=F("version") + 1)
        sale.status = Sale.Status.RETURNED if fully else Sale.Status.PARTIAL
        sale.save()
        audit.record(Action.REFUND, "sales", request=request, user=user, instance=ret,
                     new={"sale": sale.number, "refund": refund, "method": refund_method},
                     message=f"Return {ret.number} for {sale.number}: refund {refund:,.2f}")
    return ret


def _give_back(sale, item, base_qty, restock, ret, user):
    """Walk the original batch allocations; put resellable goods back into the batch they came from."""
    left = base_qty
    allocations = list(item.allocations.select_for_update())
    for i, alloc in enumerate(allocations):
        capacity = alloc.base_quantity - alloc.returned_base_quantity
        part = left if i == len(allocations) - 1 else min(capacity, left)
        if part <= 0:
            continue
        if restock:
            stock.post_movement(warehouse=sale.warehouse, variant=item.variant, quantity=part,
                                movement_type=StockMovement.Type.CUSTOMER_RETURN, batch=alloc.batch,
                                unit_cost=item.unit_cost, user=user, reference_type="sale_return", reference_id=ret.pk,
                                reference_label=ret.number, note=f"Return of {sale.number}")
        alloc.returned_base_quantity += part
        alloc.save(update_fields=["returned_base_quantity"])
        left -= part
        if left <= 0:
            break
