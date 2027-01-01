# Customer connections — local invitation pilot (Phase 1)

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
