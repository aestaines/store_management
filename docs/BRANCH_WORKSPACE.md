# AESBizNiz ERP branch workspace

Run `python manage.py migrate` before starting the updated application. Migration `core.0009_workspace_notifications` keeps existing statement notices and their read timestamps. Back up the database before reversing this migration because new notices can have no statement.

## Branch setup

1. In Settings, add a registered business and then a branch. Search for the business using its registered name or code.
2. Use the header to find a branch by business, branch, code or city. The first 25 matches are shown. Refine the search to find additional matches.
3. On Add location or Add POS terminal, select the business first. Search for a branch by name or code. Switching businesses clears the old branch. The server checks the combination again on submission.
4. Confirm the business and branch in the Settings list. The header sets defaults for new records. Lists retain their own filters. Editing a location or terminal keeps its original branch.

The selection lasts for the signed-in session. Reset restores the primary branch when available. Platform administrators start in platform setup. An owner can configure branches they own. To see operational figures, a user also needs an active branch assignment, business access, the relevant permission and an available module on a current plan. Removing access takes effect on the next request.

A switch does not reassign a user, move a checkout or change the branch on another transaction form. POS uses the primary assignment. Legacy installations without registered businesses retain their existing dashboard.

## Inbox

Open the bell for the four latest notices. View all opens the paginated inbox. Opening a notice marks it read. Mark read and Mark unread change only your own copy.

| Event | Recipient | Destination |
| --- | --- | --- |
| Statement or payment change | Existing billing recipients | Statement |
| Confirmed subscription setup or change | Business owner | My subscription |
| Personnel completes invitation or assisted activation | Owner and administrators with personnel management permission | Personnel for that business |

New registration requests remain a platform work queue. Processing a request updates the pending count. For new modules, add the delegated permission and trusted route in `apps/core/notices.py`, publish inside the event transaction, and test recipient isolation and loss of access. New personnel and subscription events are in-app only.

## Dashboard acceptance

- Check platform counts for registered businesses, current subscriptions, new registrations and payments under review.
- Compare two assigned branches with different subscriptions. Check sales trends and today's average, inventory alerts and movements, and month-to-date spending by category. Stock counts cover active products with stock records at that branch.
- Suspend a dependency and reload. The dependent cards should disappear. Check that the original POS branch stays unchanged.
- As new modules launch, consider late attendance by shift, payroll approvals due, purchase orders past due and delivery on-time rates. Each needs its own permission, branch filter and subscription check.

## Inventory monitor

Choose the operational branch, then open **Stock overview → Inventory monitor**. Use the location selector to check one warehouse or all active locations in that branch. Product and SKU searches update the tab counts. Use **Refresh** for a new snapshot. Select a product to inspect physical balances.

- The stock tabs cover active SKUs, including those without a balance at the selected location. Available quantity excludes expired lots and subtracts reservations. Zero and negative balances are out of stock. Positive balances at or below the product reorder level are low.
- With movement access, the monitor ranks the last 30 local calendar days of POS sales minus customer returns in base units. Fastest moving ranks positive net sales from highest to lowest. Slowest moving ranks SKUs still available from lowest to highest, including items with no sales. Compare products with similar units.
- Suggested orders target the largest of the minimum stock level, the first sellable increment above a positive reorder level, and 14 days of average net demand if movement access is granted. Quantities round up to whole units or thousandths for fractional units. Check outstanding orders, lead times and incoming transfers before buying. No purchase or stock change occurs.
- Expiry access adds positive lots grouped by batch and location. The upcoming window includes today through day 30. A lot expiring today remains sellable today.
- Transfer access adds pending and in-transit records involving the selection and visible at both ends. Standard transfers complete immediately and appear in transfer history.
