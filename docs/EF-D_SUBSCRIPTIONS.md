# EF-D business subscriptions and setup

This deployment-only pilot computes prospective tenant entitlements. Existing views, APIs, menus and operator permissions remain unchanged. A ready result does not authorize a person, confirm a terminal lease or certify a sale. Keep existing access controls and restrictions until the central policy and migration comparisons are accepted.

## Rehearsal on an isolated copy

Back up the database, inspect the migration plan and apply migrations. Core 0002 adds plan revisions, a current subscription per business and links for included and suspended modules. It does not enroll businesses. Review and synchronize the [registry](EF-C_REGISTRY.md) first.

Use reviewed IDs from the copy. The example uses business 12, branch 32 and operator 57. Plan names and module selections are examples only.

```shell
python manage.py sync_module_registry
python manage.py sync_module_registry --apply
python manage.py provision_subscription --business 12 --plan example --revision 1 --compatibility --module aes.platform.organization aes.retail.catalog aes.retail.inventory aes.retail.sales aes.retail.pos
```

Review the preview, then repeat the enrollment command with `--apply`. Include all dependencies explicitly. Use compatibility only for an existing business whose intended entitlements have been reviewed. The flag records provenance and grants no exceptions. For a new business omit the flag. No subscription or an unavailable module yields a negative decision. Platform Users cannot be included. Creating a new revision leaves previous subscribers unchanged. The initial enrollment command refuses conflicting revisions and replacement of existing subscriptions.

```shell
python manage.py module_readiness --business 12 --module aes.platform.organization
python manage.py module_readiness --business 12 --module aes.retail.pos --branch 32 --operator 57
python manage.py set_module_availability --business 12 --module aes.retail.catalog --operation suspend --reason "Scheduled maintenance"
```

Suspension and resumption require a reason and preview by default. Append `--apply` to persist. Use `--operation resume` to remove the suspension. Suspending catalog also prevents readiness for dependent POS in that business. Other subscribers retain their plan. Resumption cannot bypass expiry or missing dependencies. Help is protected from suspension. Writes and audit events share a transaction. Audit entries identify the command, so preserve deployment operator logs for attribution.

## Operational boundaries

Terms include the start and exclude the end. The initial command starts immediately with no end date and never replaces an existing enrollment. The initial enrollment command does not issue statements. See [manual subscription billing](SUBSCRIPTION_BILLING.md) for priced revisions and verified renewals. Plan module sets are fixed through the provisioning command. Do not edit them through the ORM. Availability also requires synchronized, code-matching definitions. A registry update can require resynchronization.

Organization setup can start without personnel. For POS, select an active branch belonging to the business, an active default warehouse, an active terminal and an operator with that active primary assignment. Business membership, capabilities, resource checks and transaction rules remain separate.

Before enforcement compare current access against proposed results on a protected populated copy. Review every difference and decide downgrade, in-flight transaction and retention policies. Preserve tenant records and audit history. Reversing core 0002 removes subscription data. Restore from a tested backup if rollback is necessary.

## Platform subscription management

The operator commands above remain available. The platform interface also supports switching revisions, setting an end date, renewal and pausing a business. This phase controls the role planner. It does not collect payments, enforce plan limits on legacy routes or grant staff permissions.

### First business

1. Sign in as an active platform super administrator and open Administration → Subscriptions. A new installation offers **Initialize registry**. It registers the shipped definitions once. If an existing registry is outdated, use the reviewed deployment sync procedure in [EF-C](EF-C_REGISTRY.md).
2. Open Plans → New plan. For a trial, use code `retail-basic` and revision `1`. Select POS Terminal, Purchases and Reports. Review the required additions of Sales, Inventory, Catalog and Suppliers. Publish after checking the complete list. This example is a module package with no price or default billing period.
3. In Businesses, find the active business by name or code, choose Enroll, select a plan revision and click Load plan. Leave individual suspensions unchecked for normal enrollment. Choose Active and optionally specify an end date in the displayed time zone. Enter a reason and review the affected modules. Confirm to apply. The signed review expires after 15 minutes.
4. Sign in as the primary business owner. Open Organization Management → Job Positions → Plan roles. Cashier, Stock Viewer and Sales Viewer should now be offered for active positions. The owner still needs to create or select the recommendations. The platform administrator never acquires an owner recommendation through enrollment.
5. Check a second business under its own login. Publishing a plan and enrolling the first business must leave the second unchanged.

### Maintaining unused plans

As a platform super administrator, open **Subscriptions → Plans**. Use the pencil to edit an unused revision, review the modules and terms, then confirm. Use the trash icon to review and confirm permanent deletion of that revision. Both actions are audited.

A **Protected** lock indicates an existing subscription (including paused or expired), a previous assignment recorded in subscription history, or a billing statement. Publish a new revision to change the package. The server rechecks usage on confirmation.

### Changes and renewal

- Publish a new revision before changing a shared package. Switching a business preserves its start time and changes only its own plan reference. Review the removed modules. Existing roles and transaction history are retained.
- A checked suspension applies only to this business. Suspending Catalog also blocks its dependents. Uncheck to resume. A suspension is remembered when a module leaves and later returns to the plan. Help cannot be suspended individually.
- To pause all planned access, change the state to Paused and record the reason. To resume or renew, choose Active and set a future end or clear it for an open-ended term. A past end requires renewal before reactivation. Scheduled starts remain in force.
- Review entries are scoped to the operator and business. Changes to plan selection, dates, suspensions or the subscription after review require a fresh review. Confirmed changes and the operator's reason are recorded in the audit log.

### Release sequence

Publish only trusted module definitions. Check business eligibility, staff capability, branch scope and resource ownership at each backend entry point before using the plan to drive live menus. Pilot the product-to-purchase-to-sale-to-report cycle with two independent businesses. Use the manual renewal workflow only after agreeing on commercial terms. Never infer payment or a staff grant from an active plan.

### Public plans and store registration

Core 0007 starts every plan as private. In **Subscriptions → Plans**, choose **List publicly** for an active, priced revision and confirm. Check the code, revision, price, period and module names first. **Hide** removes the offer from public pricing and registration. Hide unused listings before editing or deleting. Hiding has no effect on existing subscribers. Publish only packages that are ready to offer.

Visitors can try a local sample checkout at `/`, explore `/features/`, compare offers at `/pricing/` and request setup at `/register/`. With no public offers, the pricing page invites a quote request. The sample checkout resets on reload and does not write sales or stock. No signup payment is taken.

A consented submission saves contact details, branch count and the requested terms for follow-up. The bell counts new requests for platform super administrators. Open **Subscriptions → Registration requests** to search and filter requests, contact the owner separately, mark Contacted and close after review. Verify the contact and ownership independently before using Add business and the normal enrollment process. Requests do not create logins, business records or subscriptions. The new-request count clears as requests leave New.

Use a shared Django cache and correctly configured client IP handling on multi-worker deployments. The form limits submissions to ten attempts per remote address in ten minutes. Set an appropriate retention period for contact information and review stored requests regularly. Closing a request retains it.

### Public ERP application directory

Migration core 0008 seeds 23 marketing pages at `/applications/`. Point of Sale, Inventory, Purchasing and Business Reports start in Beta. Other pages describe planned products. These are initial editorial choices. Review all listings before advertising them. The marketing catalog is separate from the operational module registry, plans and permissions.

As a platform super administrator open **Subscriptions → Applications**. Add a listing or use the pencil to edit the name, summary, features (one per line), icon, category, release stage and display order. Public URL slugs are permanent. Clear **Publish on website** to remove a page from the directory, related results and direct access while retaining inquiries. The first six visible featured listings appear on the homepage, ordered by display order then name. The sample checkout belongs to the seeded `pos` listing and disappears from the homepage when that listing is hidden.

| Published stage | Visitor action |
| --- | --- |
| Available | Request subscription |
| Beta | Request early access |
| Coming soon | Join waitlist |
| Planned | Express interest |

All four actions capture consented requests for manual follow-up. No action takes payment, grants access or schedules launch emails. The bell includes new inquiries. Click the request count on an application to see all matching records in **Registration requests**, including closed requests. Counts reflect request records, not unique businesses. The original app name and requested action remain on each record after changes to a listing. The normal plan registration form remains available separately.
