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
   displayed separately). Regular order prices require explicit buyer agreement; RFQ prices are references. Validate quantity,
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

### Regular ordering (published retail or approved wholesale price)

The seller receives a **Pending review** order request. Staff with the explicit
review capability checks the selected branch's default selling warehouse,
allowed packaging units, quantity, current price, stock/expiry, fulfillment
date and available payment methods. If everything matches the submitted request,
send an order confirmation; if cost, quantity, substitutions, fees or date
changes, send a revised offer which the buyer must accept. Confirm only when
stock/fulfillment is feasible. A direct confirmation is sufficient for an
unchanged priced order; no separate formal quotation is required by the
application's workflow.

### Negotiated bulk / price-on-request

An approved reseller, business or distributor may place a regular order at an explicitly published wholesale price. A request for quotation (RFQ) is required where price is on request, where the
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

## Target operational and financial posting boundary

The stock-reservation, payment and sale-posting steps below are future phases. The initial pilot recorded seller confirmation and fulfillment status only; the payment coordination extension below now records manual verification and collection status and links existing credit sales.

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
   seller review queue, explicit price agreement, fulfillment status and buyer notification center. No stock or financial posting.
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
6. Delivery operations, additional notification channels, returns, and optional online payment gateway.
   Integrate only reviewed providers; separate configurations and sandbox tests.

Avoid moving the project to a second platform or duplicating the database.
Develop and local-test on `develop`, then merge to `master` after acceptance.

## Order-request pilot implementation

The independent module is `aes.commerce.orders` (E-commerce & Online Ordering).
It requires Catalog, Customers, Inventory and Sales, an active storefront branch
and default warehouse. Registered buyers use the existing customer portal and may browse and submit regular orders without a customer-record connection. A linked approved account is required for approved trade pricing and credit. Explicit account suspension still blocks ordering. Only the primary business owner can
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

Demo Ana (with or without an approved customer connection) can browse products, add quantities,
update or remove lines in a separate cart per seller/branch, select order request
or RFQ, pickup/delivery, date and contact details, and submit. The immutable
request snapshot contains the selling units, quantities, customer, branch and
published buyer-authorized prices. Regular orders require agreement to the
displayed product prices. The seller can review, confirm, reject, update the
pickup/delivery status and mark completed; the buyer receives in-app notices
and can cancel while submission/review is pending. Confirmation and completion
are operational status updates only, not an invoice, reservation, receipt or
financial posting.

Remaining phases: formal versioned quotation and buyer acceptance, confirmed
sales orders and inventory reservations, automatic financial posting, delivery
and returns. Payment coordination is described below; no live inventory or new financial records are written by order requests.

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
to grant **View branch online order requests** and optionally **Review, confirm, reject and update online order status** to the appropriate position. Configuration remains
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
for the chosen request type. Both order types use approved wholesale pricing
when explicitly published and the buyer is eligible, otherwise published
retail or price on request. Regular orders require a price for all selected
items and the buyer's agreement; RFQs can include unpriced items. Unknown prices never count as
zero. The summary shows the sum of known selected line subtotals and clearly
identifies any pricing still required. Plus/minus adjusts one selling unit,
and direct entry supports fractional quantities only for decimal selling units.
Regular orders snapshot agreed product prices; RFQs retain reference amounts. Neither is a payment or invoice.


### Priced orders and customer notifications (current development pilot)

- Why prices can be missing: the seller intentionally controls the publication
  mode independently of ERP product prices. Previously, the first/default
  choice was Price on request. Existing quote-only listings are not changed
  automatically. The publication UI now defaults to Retail price, displays the
  count using Price on request, and allows explicit bulk republishing.
- Alexis Minimart owner: Customers → Customer connections → Storefront &
  catalog, filter Published, choose a page size, select the desired products,
  choose Retail price or Retail + approved wholesale prices, then Publish /
  update selected. Repeat for all pages needed. Review real prices before
  publication. No cost prices or unauthorized wholesale prices are exposed.
- A normal order is the default in the cart. A buyer with approved trade
  classification (reseller, business or distributor) receives the published
  positive wholesale price when available; otherwise the published retail
  price applies. Retail or wholesale prices used are shown on the cart cards.
  No automatic quantity-tier discounts or credit are granted.
- The buyer selects products, reviews subtotals, chooses pickup/delivery,
  supplies contact information and agrees to actual displayed product prices.
  Delivery needs an address and requested date. The date is a request, not a
  confirmed slot until the seller confirms. The server signs the selected price,
  quantity, unit, currency and cart revision; changes require renewed consent.
  The signed price token is not a substitute for authorization or validation.
- Sellers with the existing review permission can start review, confirm agreed
  regular orders, mark ready for pickup or out for delivery as appropriate, and
  mark completed; rejection/cancellation requires a reason. The seller must
  check stock and the proposed date manually. A missing or past delivery date
  cannot be confirmed. No silent changes to agreed price or quantity. Legacy
  orders without an agreement and RFQs cannot be confirmed by this workflow;
  formal seller quotes, revisions and acceptance are a subsequent phase.
- The customer portal bell displays the number of unread order notifications.
  Each successful order status transition creates a durable buyer-only event;
  opening a notification marks it read and goes to the order, and Mark all as
  read affects only the signed-in buyer. Order activity shows the status
  chronology. Notifications are in-app, not push/SMS/email, and the badge
  updates when a customer loads a portal page. Existing events are not
  retroactively fabricated.
- Confirmation and completion are status-only: inventory reservation, pick/pack,
  delivery fee calculation and collection, automatic invoice, sale and treasury
  posting remain separate subsequent phases. The payment extension records
  manual settlement and links a previously posted POS credit receivable.
- Apply the commerce migration with `python manage.py migrate` after pulling
  develop. No new seller route/action registry identity is introduced.

### Product variants and quick-view shopping

- The customer catalog now counts and pages **parent products**, not SKUs.
  A product with multiple published variants has one card with an option count
  and a starting price where prices differ. Searches include variant name, size,
  color and category. Infinite scrolling and filters are preserved.
- Click a card to open the responsive quick-view dialog. Its standalone product
  page is also available when JavaScript is unavailable or the link is opened
  in a new tab. The picker shows the published variant's image (or parent photo
  or placeholder), authorized unit price, quantity controls and item subtotal.
- In Catalog → Products → product details → Variants & barcodes, create or edit
  each actual sellable SKU with its own unique variant name, optional size and
  color, prices and optional variant photo. For example, a dress can have
  Small / Red, Medium / Red, Medium / Blue, with the combination stored against
  each SKU. A shoe size is text (e.g. 34, 35, 36), just like clothing sizes.
  Only real published combinations are offered. If multiple variants share a
  size/color combination, the variant dropdown distinguishes them by name.
- Size and color are optional, not inferred from historical names. Grocery and
  other simple products need no changes. Named variants without attributes
  remain selectable by their existing names, and variants with no options do
  not require an unnecessary selection. Existing listings are unchanged.
- The product dialog adds the selected listing ID and selling-unit quantity to
  the existing cart, with server-side buyer, storefront, listing, quantity and
  price validation. Size/color are rendered in cart and snapshotted on order
  lines so later variant edits do not change order history. No inventory is
  reserved or posted during cart selection.
- Apply the Catalog and Commerce migrations after pulling develop.

### Product marketing videos

A product may have one optional demonstration or promotional clip, shared by
its published variants. In the operational workspace, go to **Catalog →
Products → product details → Product marketing video**. An operator with
product update permission can upload, replace or remove a clip; a product
viewer can preview the existing clip. Create a product before attaching media.

- Upload a nonempty **MP4, up to 25 MB**. Use H.264 video (and AAC audio, if
  present) for broad browser compatibility. The server checks the container
  and video track, but does not transcode or guarantee every codec will play.
- Only a live, published storefront product shows the video badge and player to
  authenticated eligible buyers. The clip is shared across size/color options;
  uploading a clip never publishes an unlisted product or changes prices/stock.
- The picker shows the product photo first. The customer opens the video player
  on demand, with no autoplay. The same permissions are checked on each video
  request (including byte ranges used for seeking). Revocation blocks new file
  requests; it cannot recall content already viewed or buffered.
- Video files live in `private_uploads/product_videos`, not under the public
  media URL. Include this directory in the existing private-upload backup and
  capacity monitoring; allow multipart uploads of at least 25 MB plus overhead
  at the reverse proxy. Replacement/removal and product deletion clean up old
  files after commit, preserving files still referenced by a product.
- Deploy catalog migration `0015_product_marketing_video`. No registry or plan
  changes are required. The existing secure Catalog and Customer Discovery
  permissions continue to apply.

### Phase 3A — catalog and storefront management

- Product details → Variants & barcodes → **Generate variants** is an alternative
  to adding each size/color manually. Enter comma- or newline-separated options,
  a SKU prefix and shared prices, then preview. The server generates at most
  100 standard combinations per batch, skips existing size/color combinations
  (including inactive variants), and rejects duplicate or already used SKU/barcode
  codes. A signed, short-lived preview is revalidated on creation; a changed
  selection or price requires another preview. The batch uses the existing
  variant-create permission and only exposes cost entry with both cost permissions.
- Newly generated variants are active standard SKUs; no stock, barcode, image or
  storefront listing is created. Edit individual prices/photos afterward as needed.
  For measured, decimal-unit and made-to-order products use the individual editor.
- In the product detail page, **Online storefront** displays each variant's
  publication state and permitted price mode. The edit form links to the same
  section. Select exact variants and publish/update or unpublish through the
  existing owner-only storefront publication endpoint. Unselected listings remain
  unchanged, and storefront publication still does not enable ordering.
- Customers → Customer connections → Storefront & catalog now includes the
  existing **Storefront ordering settings** controls (accept requests, pickup,
  delivery) when the selected operational branch matches the storefront and the
  commerce configure capability is available. The same settings remain in the
  online order queue. Selecting a different storefront branch still pauses
  ordering and requires a new explicit activation in that branch.
- No new routes, schema migrations, module entitlements or automatic grants are
  introduced. Quotation creation/revision/acceptance is the next milestone.

- Product details now use separate Overview, Variants & barcodes, Storefront,
  POS & fulfillment, Media, Unit conversions and Stock tabs. Existing permission
  and branch visibility checks apply to both each tab and its content. Variant,
  barcode, POS settings, conversion, video and publication actions return to the
  relevant tab; the existing recipe, video and publication deep links still work.

### Shared made-to-order product options (POS and online ordering)

- For café/restaurant products, enable Made to order in Product details →
  POS & fulfillment and configure the same menu option groups used by POS (Pick
  one for Size, Sugar, etc.; Optional for extras). The default SKU's retail/
  approved wholesale price is the base; every selected option's nonnegative
  surcharge applies per selling unit. Set the base SKU's price and option
  surcharges intentionally (e.g. 150 + 60 = 210); existing SKU prices do not
  override menu charges.
- When menu choices are configured, the featured POS/kiosk menu and buyer
  storefront show only the active default variant. Publish that variant
  explicitly in Storefront. Previously published alternate SKUs are not offered
  to online buyers; existing historical records, stock, barcodes and variants
  are not deleted, repriced or archived. Explicit POS SKU lookup and existing
  parked kiosk orders remain supported. Ordinary stock variants and products
  without configured choices continue to use individual SKUs.
- The online product picker enforces required groups and optional add-ons.
  Orders with the same SKU but different choices are separate cart lines;
  identical configurations merge. The server validates the menu revision and
  picks, calculates surcharges from product configuration, honors published
  price visibility (including quotations and approved trade prices), and stores
  choice labels and reviewed prices in the immutable request. Stale or now
  unavailable cart configurations must be removed and re-added. No sale,
  ingredient deduction, inventory reservation or kitchen ticket is created by
  an online request.
- Apply commerce migration `0005_menu_options` before using the new cart.
  Existing ordinary cart/request lines receive empty configuration fields;
  historical prices are unchanged. After configured lines are created, reversing
  the migration requires resolving duplicate SKU configurations first.

### Open shopping, storefront branding and documented credit

- The customer portal opens to Discover businesses by default. It shows all
  explicitly published, active, entitled storefronts, even where the buyer has
  never established a connection. My connections retains optional invitation and
  trade-account linking. Regular priced order/RFQ carts need no relationship
  approval; the request snapshots the buyer's display name and contact. Unlinked
  orders have null customer/relationship fields, not synthetic ERP customers.
  Existing linked order records and approved trade pricing are unchanged.
  Owners cannot order from their own storefront; explicitly suspended or
  inactive linked customers remain blocked. Publication and ordering opt-in,
  live plan, branch and price checks still apply.
- In Customers → Customer connections → Storefront & catalog → Business logo /
  image, or Customers → Storefront branding, choose a photo or logo. Personnel
  with Customers view and update permissions can use the branding tool for the
  selected storefront branch; no credit or publication permissions are granted.
  The image appears on discovery cards and the catalog header, replacing the
  fallback product thumbnail. JPEG, PNG, WebP up to 10 MB are verified, resized
  and re-encoded without metadata. Uploading does not publish a storefront.
- For credit, configure Customers → Customer connections → Credit applications
  in the storefront branch. Enable documented credit applications and optionally
  enter the offer/eligibility description. Changing the storefront branch pauses
  new credit applications until re-enabled in the new branch. This requires the existing credit
  policy and Financial obligations features/entitlements. Customers can apply
  directly with their requested limit, payment term, purpose and a PDF/image
  supporting document. My credit displays their own applications and decisions.
- The owner reviews the queued application and downloads the private document.
  Decline with a reason, or explicitly approve a limit and terms, linking an
  existing unlinked customer or creating a customer. Existing approved customer
  links are retained. Approval enables the existing credit policy with overdue
  blocking; no automatic trade classification or receivable is created. The
  existing POS credit checks still apply. In-person credit arrangements may use
  the existing credit-policy management flow; the payment extension below now
  lets approved customers choose credit and links the existing POS receivable.
  Quotation conversion and automatic settlement remain future work.
- Uploads are stored under private_uploads/customer_portal; include this in
  backups and restrict filesystem access. Evidence is served only as an
  attachment to the authorized seller owner in the original branch. PDF files
  are checked for basic format and size, not malware-scanned; scan documents
  before opening and establish a production retention/deletion policy.
- Apply customers migration 0008 and commerce migration 0006. Rolling back the
  latter after new unlinked orders exist requires data reconciliation first.
  No page/capability registry expansion or automatic subscription changes.

### Online checkout payment coordination

After updating `develop`, run `python manage.py migrate` (commerce migration
0007). Existing storefronts default to cash at pickup and COD; historic requests
are not retroactively marked paid or assigned a payment method. Do not roll back
the migration after payment events have been recorded without reconciling and
backing up payment evidence and history. No new page
registry identity or subscription revision is necessary.

As the primary business owner in the storefront branch:

1. Open **E-commerce → Online order requests → Payment methods** (also available
   in Storefront management). Enable pickup and/or delivery in ordering settings.
2. Enable the accepted channels: cash at pickup, cash on delivery, GCash, Maya,
   bank transfer, card at pickup, or customer credit. For digital channels,
   enter the receiving account details and payment instructions only; never
   store provider secrets, passwords, PINs, or OTPs. No payment gateway is used.
3. A regular order contains a snapshot of its selected method and agreed product
   amount. Pickup-only methods cannot be used for delivery, and vice versa.
   Quote requests do not collect payment. Delivery charges are not included.
4. Confirm the order only after checking its availability and date. For digital
   payment, the buyer sees the receiving instructions after confirmation, sends
   the exact amount externally and uploads a reference and a JPEG/PNG/WebP
   screenshot (up to 10 MB). If the configured instructions change, the buyer
   sees a warning instead of the old account, but can submit proof of a payment
   already sent. The owner verifies actual receipt in the receiving account,
   enters the exact received amount, or declines with a reason. The buyer
   receives payment-review/verified/declined events and may retry a declined
   proof. Duplicate verified references are blocked per business/channel.
5. For cash at pickup, COD, or card at pickup, the owner records the full received
   amount after the order is ready/out for delivery. A card transaction reference
   is required; no card number is collected. Completing the order requires
   settlement. Digital orders require verification before pickup/dispatch.
6. Credit is offered only to a buyer with an approved, active customer link and
   enabled credit policy, matching currency and available limit, with Financial
   obligations enabled and ready. The limit/overdue rules are checked at order
   submission and confirmation. Unlinked credit requests count against other
   online credit requests; POS enforces its actual exposure rules independently.
   For orders created before commerce 0008, the owner posts the matching
   full-credit sale in POS using its existing workflow, then links the sale
   number in the order's Payment panel. New orders use the integrated posting
   workflow described below. The link
   must match the customer, business branch, product configurations, quantities,
   units and agreed amount and cannot reuse a receivable. Accounts receivable
   and its collections remain authoritative. Price, tax or discount differences
   must be reconciled before linking.
7. The owner alone configures channels and verifies/records payments. Authorized
   order personnel can still manage operational status. Proofs are private,
   re-encoded images served as attachments to the authorized seller owner.
   Refunds are not implemented: cancellation is blocked while proof is under
   review or a payment or credit sale has been recorded.

The order payment panel is a coordination record, **not** a sales invoice or a
treasury journal. Manual cash/digital collection does not create a sale,
inventory movement, fund entry or invoice, and credit linkage does not create
another receivable. The business must reconcile actual cash/digital receipts
through its existing financial process to avoid double posting. The integrated order-to-sale conversion for new orders is described below.
Delivery-fee agreement, refunds and gateway integration remain separate
development phases.

## Stock-aware ordering and POS posting (commerce 0008, inventory 0008)

For a newly submitted regular order, the storefront branch's active default
sales location is used. The public listing and product picker show sellable
quantities in selling units, not business-wide inventory. Expired, isolated,
sealed and reserved stock are excluded. Made-to-order products compute servings
from configured recipes, including required options and selected extras;
different cart configurations share the same ingredient capacity. Cart entries
are not reservations. Quantity increases and submission are validated on the
server, not just by the browser's plus button.

A regular order holds stock for **30 minutes** pending seller confirmation.
Confirmation rechecks availability, then keeps the reservation until posting
or cancellation. Expired pending requests can be confirmed only if stock is
still available. Releasing an unpaid order restores availability; RFQs remain
non-reserving inquiries for future supply. Confirmed orders block competing POS
sales even if negative stock is enabled. The original fulfillment location is
pinned on the order; moving a storefront does not move its reservations.

For these new orders only, after confirmation:
- Cash at pickup / COD / card: mark ready or dispatched, record actual receipt,
  then select **Process in POS** as the primary owner.
- GCash / Maya / bank: verify actual receipt and evidence, then process in POS.
- Approved customer credit: process in POS after confirmation using the approved
  terms and current credit-limit check; enable the POS credit action and
  Accounts Receivable. Credit is posted directly, not manually linked.
- Select the authorized terminal and open its shift if required. The locked
  order shows its agreed lines and total; post the order and issue the standard
  POS receipt. Payments and stock movements are recorded through normal POS
  checkout; credit generates one receivable. A repeated checkout cannot create
  another sale. Complete fulfillment from the seller's order detail.
- A previously posted order is not cancelled through online ordering. Use the
  reviewed returns/financial reconciliation workflow. No automatic refund,
  payment gateway, delivery charge or dispatch workload scheduling is included.
  A tax-exclusive storefront with taxable items must request a quotation
  rather than accepting a regular order at a misleading tax-exclusive total.

Run `python manage.py migrate` after pulling. Existing orders retain their
legacy payment/linkage workflow; migrations do not retroactively reserve or
post historical orders. No page registry changes are necessary.
