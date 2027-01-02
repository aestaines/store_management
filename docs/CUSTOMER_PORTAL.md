# Customer connections — local invitation pilot (Phase 1)

Historical Phase 1 description; see the latest [open shopping, branding and credit workflow](ECOMMERCE_ROADMAP.md#open-shopping-storefront-branding-and-documented-credit) for current behavior.

This additive milestone reuses the existing authenticated User and the
business-scoped Customer directory. A portal profile is not a staff membership.
One profile can apply to multiple businesses, each with one independent
relationship. No link is inferred from email, name, or a guessed customer ID.
Only the current primary owner of the selected, entitled business branch reviews
requests. The owner explicitly links an existing active unlinked customer or
creates a new one. Linking preserves loyalty history and existing transactions.
A suspended connection retains its customer and audit history.

The feature is **local development/test only**; public account signup, mailbox
verification, published storefront discovery, order submission, credit policies
and payment collection are subsequent milestones. No financial transaction is
created by these workflows. The owner-only management page is guarded separately
from the existing staff directory; no new staff route selectors or capability
grants are registered by this milestone. Customer-only accounts have an explicit
route boundary even if the portal flag is later disabled.

## Setup on the local test database

Use a local MySQL/MariaDB test database. Enable the existing business workspace and reviewed Customers module (included
in the business's active subscription), with DEBUG and APP_ENV=development or
test. Set `ERP_CUSTOMER_PORTAL_ENABLED=true` in the local .env.

    python manage.py migrate
    python manage.py create_portal_customer --username demo-ana-portal --email ana-portal@example.test --name "Demo Ana"

The command prompts for a password securely, never changes existing accounts or
creates staff privileges, and is disabled outside a local development/test
database. Use a test email if OTP is bypassed in an allowed test environment;
use an email that can receive OTP if that feature is enabled. An existing
non-platform account may use the same login and select Customer portal from the
account menu. A customer-only account lands directly in the customer portal.

## Acceptance test — Alexis Minimart

1. As the Primary Owner select MART > MAIN STORE and open Customers >
   Customer connections. Enable connections and copy the invitation code.
2. In a separate browser session sign in as demo-ana-portal with the password
   set above. Open /customer-portal/ if needed. Submit the code and Demo Ana.
3. The buyer sees Pending approval. No Customer record is created yet.
4. In the owner session return to Customer connections > Review. Search for the
   existing Demo Ana record. Verify the person's identity independently and
   choose Approve and link customer. Only create a new customer when no record
   exists. A customer already linked to another portal profile cannot be linked.
5. Refresh the buyer portal. Alexis Minimart should show Approved. The buyer
   cannot open POS, internal customers, accounting or business administration.
6. Suspend the relationship from the review page, confirm Suspended as the
   buyer, and resume. Disabling invitations or rotating the code prevents old
   codes from being reused; approved links remain intact. Rejected requests
   are retained and cannot resubmit automatically in this pilot.
7. Repeat with a second business the buyer is invited to. The two relationships
   are separate. No access to the other business's internal rows is available.

This milestone does not permit shopping yet; do not use it as a public
customer registration system. The next phase establishes customer credit
classification and policy, followed by published discovery and sales orders.

## Phase 2 — owner-managed customer credit

Enable `ERP_CUSTOMER_CREDIT_POLICY_ENABLED=true` in the local development
environment after migrating. Keep the reviewed Customers, Treasury, Financial
Obligations and POS credit pilot enabled. This flag is independent of portal
connection approval. Existing credit sales and verified external receivables
are preserved. New POS credit sales require an enabled customer policy, a
positive credit limit, same currency, a due date within the maximum agreed
days, and sufficient available credit. By default overdue debt blocks new
credit purchases. Changing a limit or turning off new credit does not alter
any original debt or prevent collections.

In Customers > Demo Ana > Credit account, the current primary owner can choose
Individual, Reseller, Business or Distributor, approve a credit limit, payment
terms and overdue policy. Exposure is business-wide (including inactive
branches), calculated from the existing receivables minus valid document-level
collections. No balance is persisted on the customer. The credit policy
assumes one currency per customer across the business; mixed currency records
need review and are blocked, not converted.

Clerk Clark still requires the existing POS credit sale capability. POS search
shows only approved payment-term hints, never private balances, to authorized
credit personnel. A customer can still purchase for cash with no approved
credit policy. The checkout server checks the current limit and overdue status
after locking the customer, including old receivables from other branches.
The initial pilot is still full-credit only; credit down payments and exception
approval workflows are later milestones.

If the new feature flag is off, the previous opt-in POS credit pilot continues
to operate without policy enforcement. Do not disable the flag to bypass a
configured business's credit controls. External debt registration remains
available as verified historical debt recording, not as a new credit checkout.

## Phase 3 — authenticated discovery and published catalogs

After migrating, enable `ERP_CUSTOMER_DISCOVERY_ENABLED=true` in the development
environment. The local-only customer portal, reviewed Customers and Catalog
modules, active subscription and active catalog branch remain prerequisites.
No business or item is published automatically. As primary owner, open
Customers > Customer connections > Storefront & catalog. Save an explicitly
reviewed storefront name, description and catalog branch; publish it whenever
ready. The catalog branch supplies currency; it does not reserve or promise stock.
Enabling discovery requests additionally requires the existing connection-request
switch to be on. Turning that switch off stops both invitation and discovery
requests, without revoking approved relationships.

Select up to 1,000 sellable variants at a time (search by name or SKU, filter status)
using the page size selector (25, 50, 100, 500 or 1,000; default 25)
and choose price visibility: quote only, retail, approved trade only, or both.
Select all applies to the current page. Publication retains active filters and page size.
The published price is a live reference from the existing variant selling price
and wholesale price. Trade price is visible only to an approved, active linked
customer classified as Reseller, Business or Distributor; credit approval is
separate. A zero wholesale price does not advertise a trade price. A hidden,
unpublished, inactive or out-of-scope product never appears. To prevent an
archived product reappearing after reactivation, unpublish it explicitly.
Unpublishing a storefront immediately hides its discovery listing and catalog;
existing relationship and invoice history remains unchanged.

The buyer opens Discover businesses and may search published names and descriptions,
browse explicitly published variants and request a connection without learning
the private invitation code. All connections still require owner approval.
The buyer catalog uses grouped categories, name/variant/category search, and
24-item incremental batches loaded as the buyer scrolls. A Load more products
link provides a manual fallback. Categories and counts are derived only from
currently visible published listings.

Only published display names, descriptions, product/variant names, category names,
selling units, product photos and explicitly chosen reference prices are displayed.
Publishing a variant also makes its existing variant photo (or parent product
photo) visible to buyers. The portal serves bounded, freshly authorized WebP
thumbnails, without original file paths or image metadata; missing or unsupported
photos display a placeholder. Unpublished/inactive/out-of-scope listings cannot
be requested via the thumbnail or incremental-listing routes. Internal costs,
SKU/barcodes, stock quantities, tax identity, unreleased products and contact
records are not exposed. No order, reservation, payment or delivery is created;
those are separate upcoming phases.

## Buyer presentation and future commerce

My businesses and Discover businesses use full-card catalog links when a
storefront is visible. Cards may show a representative thumbnail of a currently
published product; an unavailable catalog remains a non-clickable status card.
The buyer may switch light/dark mode from the header, or select Light, Dark,
System and the existing palettes in Appearance preferences. These settings
are persisted per account and do not change a seller's preferences.

The planned independent E-commerce & Online Ordering application and the
proposed regular-order/quotation/fulfillment flow are described in
[ECOMMERCE_ROADMAP.md](ECOMMERCE_ROADMAP.md). No plan entitlement, order
submission, payment or inventory posting is introduced solely by this UI change.
