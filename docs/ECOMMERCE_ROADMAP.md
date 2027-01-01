# AESBizNiz E-commerce & Online Ordering

## Current state and commercial boundary

The public website already contains the planned Online Ordering listing
(`MarketApplication.slug = ordering`). The customer portal has authenticated
buyer accounts, reviewed customer connections, business discovery and explicitly
published product catalogs. None of those features is an order, reservation,
quote, sale or payment.

E-commerce is a distinct **development-pilot** application (`ecommerce`) in the trusted
application directory under Retail Management. Keep the existing website slug
rather than duplicate the offering. Do not advertise checkout as released or
make a subscription charge for an unimplemented module.

Runtime module identifier (order-request pilot; later stages require review):
`aes.commerce.orders` (online ordering, RFQs, quotations and fulfillment queues).
The Django app is `apps.commerce`. Reuse existing catalog, customers,
inventory, sales, treasury and receivables through their reviewed services.
Don't fork products, customer master records, available stock, invoicing or
financial ledgers. The module requires Catalog, Customers,
Inventory and Sales, and a selected active storefront branch with an active
default selling warehouse. Treasury and financial obligations are required when
using their payment/receivable capabilities. Additional integrations stay
separately entitled.

The platform administrator synchronizes the new released module, creates or
revises a subscription plan, and assigns/upgrades an opted-in seller using the
existing billing/plan-change workflow. Existing plan prices, revisions, and
active subscriptions are not changed automatically. The seller explicitly
enables online ordering and sets fulfillment/payment rules; publishing a
catalog alone does not authorize orders. The buyer uses the existing account
and customer portal. No new business personnel role or tenant membership is
granted to a buyer.

## Buyer journey

1. Open a published business card and browse its grouped product catalog.
2. Add a sellable variant with a quantity in its selling unit; increase/decrease,
   edit or remove lines. Keep separate carts per seller/branch and display the
   number of distinct lines and total requested quantities (different units are
   displayed separately). Reference prices are not binding. Validate quantity,
   unit, product scope, eligibility and current price again on the server.
3. Choose regular order request or bulk quotation request. Provide requested
   pickup/delivery date, contact details and optional note; only offer
   fulfillment methods enabled by that seller. Delivery address is required only
   for delivery and stays private. Do not collect unnecessary information.
4. Submit once, receive a reference and track status on My orders / My quotations.
   A request is not a confirmed sale and neither reserves nor deducts stock.
   Retry uses a server-issued idempotency key so a double click cannot duplicate
   the request.

## Seller workflow

### Regular retail ordering (published retail price)

The seller receives a **Pending review** order request. Staff with the explicit
review capability checks the selected branch's default selling warehouse,
allowed packaging units, quantity, current price, stock/expiry, fulfillment
date and available payment methods. If everything matches the submitted request,
send an order confirmation; if cost, quantity, substitutions, fees or date
changes, send a revised offer which the buyer must accept. Confirm only when
stock/fulfillment is feasible. A direct confirmation is sufficient for an
unchanged retail request; no separate formal quotation is required by the
application's workflow.

### Bulk / wholesale / price-on-request

A request for quotation (RFQ) is mandatory where price is on request, where the
buyer requests negotiable bulk terms, or where stock, price or scheduled supply
requires review. The seller prepares a versioned quotation with:
- reference and customer identity/branch, item/variant ID and name snapshot;
- requested vs offered quantities, packaging/selling unit, server-calculated
  unit prices, discounts, tax, delivery charge and total;
- promised lead time, pickup/delivery terms, payment/deposit/credit terms and
  quote validity date/time.

Quote only eligible approved trade pricing; a customer connection alone does
not grant wholesale pricing or credit. The buyer reviews, accepts or declines
an exact quote version. A revised or expired quote cannot be accepted as the
old offer. Acceptance creates a confirmed sales order only once after live
availability and eligibility revalidation. If insufficient stock, request
replenishment, offer partial fulfillment with explicit consent, or revise
the quote. Do not silently substitute or over-sell.

## Operational and financial posting boundary

- Request/RFQ: no invoice, cash, receivable or stock movement.
- Quotation: time-limited offer; no sale; no automatic reservation.
- Confirmed order: reserve available sellable stock transactionally, coordinate
  with the POS and other orders; preserve distinct reservation vs on-hand vs
  available quantities. If reservation fails, do not confirm. Expiry or
  cancellation releases unfulfilled reservations.
- Await payment / COD / approved credit: payment is not a sale merely because a
  proof is uploaded. Verify funds, deposit or eligible credit terms using
  reviewed capabilities. COD is recorded at collection; approved credit uses
  the existing customer credit limit and receivable services. Do not debit or
  credit treasury twice; reconcile verified collections and use the configured
  funding accounts. No customer credit is inferred from connection approval.
- Picking / packing: staff picks against the reservation using valid batches
  and expiry rules; report shortages; protect POS availability.
- Ready for pickup / out for delivery: share status with the buyer. Use the
  delivery module when implemented; do not expose internal warehouse records.
- Fulfilled / completed: post one authoritative sale and inventory movement via
  the existing Sales/Inventory services and issue the appropriate invoice at the
  reviewed posting step. No duplicate POS checkout or invoice numbering.
  Returns, refunds, cancellations and failed deliveries follow the existing
  controlled reversal and financial reconciliation services. Never delete
  completed orders to hide corrections.

The exact accounting/invoicing trigger, offline behavior, deposit handling and
delivery proof must be reviewed with the existing sales, invoice and accounting
contracts before production release.

## Status model (proposed)

Use separate order, quotation, payment and fulfillment states rather than one
ambiguous catch-all status.

- RFQ: Submitted → Under review → Quoted → Accepted / Declined / Expired /
  Cancelled. Revisions create immutable new quotation versions.
- Order: Submitted → Confirmed → Picking → Packed → Ready for pickup /
  Out for delivery → Completed. Alternate terminal states: Rejected /
  Cancelled. A later return is a linked corrective record.
- Payment: Not required / Unpaid / Awaiting verification / Partially paid /
  Paid / Credit approved / Refunded, each determined by recorded financial
  actions rather than an editable badge.

Use an audit trail, scoped notifications and a human-readable reference on
both buyer and seller views. Staff can only review the selected business and
authorized branches, with separate capabilities for review, quote, confirmation,
payment verification and fulfillment. Platform operators configure subscriptions
without obtaining access to tenant orders.

## Example: Alexis Minimart

Demo Ana requests 20 packs of rice and 10 cases of cooking oil for replenishment
of her own store. The request appears in the seller's E-commerce queue.
A seller confirms the offered packaging, bulk price, quantity available,
pickup date and payment terms in a quotation. Demo Ana accepts the quote;
the business reserves the available inventory and prepares the order. Verified
payment/COD or approved credit is processed using existing services, and
fulfillment creates the sale and corresponding inventory/financial records.
Actual prices and availability come from Alexis Minimart, not the example.

## Implementation and acceptance gates

1. Buyer presentation (completed): full clickable business cards, published product
   photo as cover where available, category browsing, incremental catalog,
   persistent light/dark/system theme. E-commerce has a separate application entry.
   Browsing remains independent of ordering.
2. Commerce order-request/RFQ pilot (implemented for local testing): independent app and module entitlement,
   per-seller cart, quantity validation, idempotent submission, buyer history,
   seller review queue, audit/notifications. No stock or financial posting.
   Tests must cover cross-seller/branch IDs, invalid or inactive variants,
   relationship changes, direct route bypass, expiry of plan and duplicate
   requests. Only publish the reviewed capability to subscription plans.
3. Quotation: create/revise/accept/decline/expire, server-calculated terms, printable
   quote clearly distinct from invoices. Test stale quote, price permissions,
   scope and duplicate acceptance.
4. Confirmed sales orders: concurrency-safe reservations and POS available-stock
   integration, picking/packing, scheduled pickup, cancellation/partial supply.
5. Payment/invoicing/receivables: reviewed payment verification, deposit/COD and
   approved credit; idempotent posting, financial/inventory reconciliation.
6. Delivery, buyer notifications, returns, and optional online payment gateway.
   Integrate only reviewed providers; separate configurations and sandbox tests.

Avoid moving the project to a second platform or duplicating the database.
Develop and local-test on `develop`, then merge to `master` after acceptance.

## Order-request pilot implementation

The independent module is `aes.commerce.orders` (E-commerce & Online Ordering).
It requires Catalog, Customers, Inventory and Sales, an active storefront branch
and default warehouse. Buyers use the existing customer portal and must have an
approved connection to an active seller customer record. Browsing remains
available independently of ordering. Only the primary business owner can
enable the storefront's order requests; staff need explicit review capability
and the correct branch. Platform administrators cannot access seller orders.

Local development (existing MySQL/MariaDB business workspace and customer portal
pilot required):

1. Set `ERP_COMMERCE_ENABLED=true` in the local .env (default is off).
2. Run `python manage.py migrate`.
3. Run `python manage.py sync_module_registry --menus --apply`.
4. Run `python manage.py sync_page_registry --apply`.
5. Run `python manage.py sync_operational_capabilities --apply`.
6. Run `python manage.py prepare_commerce --apply` in local development only.
7. In platform subscription management create/review a new plan version that
   includes E-commerce and the required dependencies. Use the reviewed
   subscription change flow for the business; do not mutate a live plan silently.
8. As owner of Alexis Minimart, select the published storefront's catalog branch.
   Open E-commerce → Online order requests, enable ordering and choose permitted
   fulfillment methods. Moving a storefront to another branch pauses ordering.

Demo Ana (approved customer connection) can browse products, add quantities,
update or remove lines in a separate cart per seller/branch, select order request
or RFQ, pickup/delivery, date and contact details, and submit. The immutable
request snapshot contains the selling units, quantities, customer, branch and
permitted reference prices. The seller can start review or reject with a reason;
the buyer can see history and cancel while submission/review is pending. A
request is not an accepted order, invoice, reservation, receipt or payment.

Remaining phases: formal versioned quotation and buyer acceptance, confirmed
sales orders and inventory reservations, payment/invoicing/receivables, delivery
and returns. No live inventory or financial records are written by this pilot.

### Troubleshooting E-commerce visibility

A subscription plan alone does not activate the reviewed page and actions. After
the activation commands above, refresh the business owner's **All Applications**
workspace. A subscribed primary owner sees a setup card if the E-commerce link
cannot be presented; it explains missing pilot flags, registry activation,
subscription/dependencies, branch or warehouse setup. This card has no protected
link and never bypasses authorization.

For a read-only diagnosis of Alexis Minimart's Main Store:

```powershell
python manage.py check_commerce --business MART --branch MAIN
```

Use the actual business code and selected branch's store code if different.
The command reports the first blocking prerequisite (or ready) without changing
any records. Restart the local server after changing environment flags.

Once the registry and pilot are ready, use **Organization Management → Position
permissions → E-commerce & Online Ordering → Orders → Online order requests**
to grant **View branch online order requests** and optionally **Review or reject
online order requests** to the appropriate position. Configuration remains
primary-owner-only; granting review never grants configuration. Employees need
the selected branch assignment as well. The owner does not need position grants.

### Selective shopping cart requests

Each saved cart line has a persistent On/Off selection; existing and newly added
lines default to On. The master switch selects all currently eligible lines or
deselects all. Only the selected lines are validated and copied into an order
request or RFQ, and only those submitted lines are removed; switched-off lines
stay in the cart. Unavailable lines can be switched off or removed but cannot
be switched on again until they are eligible. The cart revision rotates on
quantity or selection changes to reject stale submissions, and duplicate
submission of an already consumed revision remains idempotent.

Each card displays the buyer-authorized price reference and quantity subtotal
for the chosen request type. Regular orders use published retail prices and
require a price for all submitted items; RFQs use approved trade prices when
available, otherwise retail or price on request. Unknown prices never count as
zero. The summary shows the sum of known selected line subtotals and clearly
identifies any pricing still required. Plus/minus adjusts one selling unit,
and direct entry supports fractional quantities only for decimal selling units.
These are reference amounts, not a binding quotation, payment or invoice.
