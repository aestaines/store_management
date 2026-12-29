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
- Transfer access shows open requests and shipments involving the selection and visible at both ends. Immediate transfers appear in transfer history.

## Correct missing expiry dates

Open Inventory → Expiration tracking → Correct missing dates with expiry view and stock adjustment access for the selected branch. Search by product, SKU, location or source lot. Verify the packaging and enter the base-unit quantity for one printed date at a time. Leave the destination lot blank to create a separate internal lot. Include the original lot in the reason when it is already in use without a date.

A correction moves units between lots in one location. It preserves the original receipt and total on hand. An expired lot immediately drops out of sellable stock. Finish open counts and resolve held sales before marking reserved units expired. Reopen the item if the balance changed. With movement access, search Stock movements for “Expiry correction” to review the paired entries, operator and reason.

## Purchase planning and replenishment

Open **Inventory monitor → Plan purchases** or **Purchase orders → Plan purchases**. The planner requires the branch's Stock overview, purchase order view and create permissions, and supplier directory view and catalogue access. It uses the existing inventory and purchasing workspace features. Stock movement access adds demand-based recommendations.

1. Choose one active delivery location and select **Review stock**. The planner recalculates the inventory monitor's recommendations for that location. Search by product or SKU.
2. Check **Open orders** for each candidate. Planned quantities include drafts and orders awaiting approval. Incoming quantities include only the unreceived portion of approved and partially received orders. Both reduce the shortage, across suppliers at that location. Cancelled and fully received orders do not reduce it.
3. Choose an active linked supplier for each SKU to buy. The planner converts the remaining shortage from base units to purchase units and rounds up to a whole unit or a thousandth for fractional units. Correct missing unit conversions or supplier catalogue links before continuing.
4. Review the supplier subtotals and select **Create supplier drafts**. Selections apply only to the current page. Each supplier gets one draft for the selected location. The planner rechecks quantities, catalogue prices and outstanding orders when saving. A stale selection stops the entire batch. Existing manual order entry is unchanged.
5. Review each draft. The catalogue supplies the purchase unit cost. Discounts and tax start at zero. The expected date uses the longest lead time from the draft date and remains blank if any selected line lacks a lead time. Edit these values as needed before submitting for independent approval.

Drafts do not add stock or send orders to suppliers. In **Purchase orders**, filter outstanding deliveries by overdue, due today, upcoming or missing expected date. These filters cover approved and partially received orders. Open a purchase order to review ordered, received and remaining quantities. Use **Receive goods** to post the actual delivery. The next planning snapshot uses the updated stock and remaining order quantities.

## Adding items to a purchase order

In **New purchase order** or **Edit draft**, select the supplier and delivery location. Search by SKU or product name. With Stock overview access, the list shows the location’s available quantity in base units after expired stock and reservations are excluded.

The form suggests the selected supplier’s positive catalogue price if you can view the catalogue. If unavailable, users with stock cost access see product cost converted to the purchase unit. Otherwise, enter the quoted unit cost. Manual prices stay editable and are preserved when switching supplier or location. Check the price before saving.

**Add low stock** adds positive balances at or below the reorder level. **Add out of stock** includes zero and negative balances. Both search the whole location, including products without a supplier link. Check that the supplier carries the selected SKUs. The buttons skip duplicates and shortages already covered by other open orders. Quantities use the same recommendations as purchase planning. If there is no configured target or demand, enter a quantity manually. The form supports 100 lines.

**Remove** takes a line out of the form immediately. Save the draft to persist changes. Removing a line never deletes the product or changes physical inventory.

## Branch stock requests

In the inventory workspace, **Stock transfers** offers two paths. **Immediate transfer** retains the existing permission to move both balances at once. **Request stock** provides separate review, dispatch and receiving steps for transfers between branches. To require the staged process for staff, grant only the required workflow actions and leave immediate transfer creation disabled.

For an existing local development environment with inventory enabled, run these commands after pulling the branch.

```powershell
python manage.py migrate
python manage.py sync_operational_capabilities --apply
python manage.py prepare_store_inventory --apply
```

The setup commands register and activate capability definitions without granting them to personnel. Staff need access to both branches and the Stock transfers page with View. Assign the relevant actions by position or personnel permissions.

| Selected branch | Action | Effect |
|---|---|---|
| Destination | Request | Choose a different source branch, both locations and base-unit quantities. No stock moves. |
| Source | Approve | A different user approves. Rejecting before dispatch requires a reason. Approval does not reserve stock. |
| Source | Dispatch | Checks available stock excluding holds and expired lots. Deducts the full shipment, earliest expiry first. |
| Destination | Receive | Enter only newly arrived quantities for each lot. Each receipt adds to destination stock. Blank lines remain outstanding. |
| Destination | Receive → Report a shortage | First save any goods that arrived. Record a reason for the remaining shortage. |
| Source | Approve → Confirm shortage and close | A reviewer other than the reporter confirms loss with a reason. This closes the outstanding amount without adding stock. |

If the missing items arrive before closure, record another receipt. A full receipt completes the transfer. Refresh after any stale-form warning. For excess deliveries, receive only the dispatched quantity and investigate the excess separately.

**Store Management** shows an in-app notice for open transfers on page load. Follow **Review transfers** or filter Stock transfers by status, branch, dates or transfer number. Open the detail page to see the actors, timestamps, quantities, lots and reasons in newest-first order. The Inventory monitor also links to pending, approved, in-transit and disputed transfers.

## Stock adjustment approvals

For the local development workspace, pull the branch and run the following commands.

```powershell
python manage.py migrate
python manage.py sync_operational_capabilities --apply
python manage.py prepare_store_inventory --apply
```

These commands register and enable the definitions. Personnel still need the **Stock adjustments** page and the appropriate actions for their branch.

| Action | Access |
|---|---|
| Draft, submit and cancel own stock adjustments | Create or edit a private draft, submit it for approval, cancel a draft or pending request, and read decisions on your requests. |
| Approve or reject branch stock adjustments | Review submitted requests and branch history. A different person must review each request. Rejections require remarks. |
| View branch adjustment history | Read submitted and posted branch records, including attached photos. Drafts are private to their creators. |
| Adjust stock directly without approval | Post changes immediately. Existing direct permissions remain in effect. Remove this permission from positions and individual overrides that require approval. |

Open **Inventory → Stock adjustments**. Users with direct posting access start on the immediate posting form. Use **Request approval instead** to start a request when both actions are available. Other users start on history. A requester can include one optional JPEG, PNG or WebP photo up to 5 MB and 16 megapixels. Saving a draft requires at least one complete row.

Open **Store Management** for counts of pending reviews and unread decisions. These refresh on page load. Expand a history row to inspect the lines, photo and remarks. Approval posts every line together after rechecking product and stock rules. A failed approval leaves the request pending. Pending requests do not reserve stock. Use **Mark as read** to clear a decision notice.

History starts with new worksheet records after this update. Use **Stock movements** for older ledger entries. A posted adjustment is corrected through a separate adjustment.

## Physical stock counts

Run `python manage.py migrate` to install `inventory.0004_physical_count_review`. This workflow uses the existing Stock counts page and permissions in the branch workspace.

| Task | Required count actions |
|---|---|
| Open an existing sheet or print a blank copy | View |
| Start a sheet | View and Create |
| Enter quantities, save progress or submit | View and Update |
| Approve or return a submitted sheet | View, Update and Apply, with no participation in entry or submission |
| Cancel an open or pending sheet | View and Cancel |

1. Open **Inventory → Stock counts** and start a sheet for one warehouse. Choose a category to limit the sheet. The sheet includes lots with nonzero recorded balances at the time it starts. New products or lots outside that list need a separate adjustment or count.
2. **Blind count** is the default. The entry screen hides expected quantities and differences. Independent stock overview permissions are unchanged. The print icon opens a blank sheet in either mode.
3. Scan into the search field using a keyboard-style scanner ending in Enter, or type the SKU or barcode and press Enter. Choose the correct batch if several lots match. Enter the actual total in base units. Press Enter in a quantity field to return to search. Scans never increment the quantity automatically.
4. Save partial progress or complete every line and submit. Enter zero for a missing item. Submission locks the sheet without adjusting stock.
5. A different authorized user opens **Stock counts → Pending approval** using the status filter. Review shortages and overages, then approve to post all differences together. Anyone who saved or submitted quantities on this sheet is excluded from approval and recount decisions.
6. Sales remain available during counting. A changed balance on a listed line blocks posting. Return the sheet with a reason to refresh the listed balances and clear all entries for a recount. The audit log retains the previous figures. Use a new sheet if the set of lots has changed.

Legacy counts outside the branch workspace keep their previous flow. Workspace counts cannot be posted through the legacy apply operation.

## Pulling out a specific batch

In **Reports → Expiring products**, **Inventory → Expiration tracking** or the expiry tabs of **Inventory monitor**, find the product, warehouse and batch. Each action targets that stock record, even when multiple products have a batch named DEMO-01.

- **Pull out batch** is for dated goods removed before or on the printed expiry date. Today counts as zero days left. It records a negative stock adjustment with a pull-out note.
- **Write off expired batch** is for dates before today. It records an expired stock movement.
- Enter the quantity physically removed and a reason. A partial removal leaves the remaining quantity in that lot. A shortfall never draws from a different lot.
- A pull-out reduces inventory. Use a stock transfer for a location change and a purchase return for a supplier return.

The batch actions require expiration viewing and either direct stock adjustment or adjustment request access. Users with both can choose **Request approval instead**. Requests do not reserve or deduct stock. Approval rechecks the lot, quantity, expiry status and held stock before posting. Find the record by batch number in **Stock adjustment history**. The ordinary adjustment worksheet continues to allocate removals automatically.

### Batch quarantine

Apply `python manage.py migrate inventory` through `0005_batch_quarantine` before restarting the app. Existing batches start with zero units in quarantine.

1. Open Expiring products, Expiration tracking or the Inventory monitor. Choose **Manage quarantine** for the exact SKU, location and dated batch. This requires expiration tracking access and direct stock adjustment permission in the current branch.
2. Set aside the physical units, enter their quantity in base units and give a reason. Quarantine and release are audited. They preserve the physical count and stock value. Include isolated units when counting the warehouse. Sale, hold and automatic transfer allocation exclude these units. Negative stock cannot override the limit while this SKU has quarantined stock in the location.
3. Review **Quarantined** in Expiration tracking. Release only eligible units. A batch may be released on its expiry date but never afterward.
4. For disposal, choose **Remove quarantined units** or **Use quarantined stock** on a batch adjustment. Submit for approval where applicable. If quarantine changes before approval, review the balance and create a fresh request.
5. For supplier credit, use Purchase returns with the original order and batch. Choose **Quarantined stock in this batch**. Enter the return in purchase units and compare with the isolated balance shown in base units. A return or disposal reduces both the physical and quarantined quantities.

### Tap menu and made-to-order sales

Apply catalog migration 0008 and sales migration 0022 with `python manage.py migrate`. Existing products remain stocked and start outside the featured menu. Product settings apply across the business.

- In Catalog → Products create a drink with the cup unit, retail price, optional image and **Made to order** enabled. Leave the SKU blank to generate one. To correct the mode on an unused product, open its detail page, set **Made to order** above the photo and save with the disk icon. This applies across branches and variants. Existing stock, reservations, sales, movements, orders, transfers, active counts, unresolved adjustments or held carts can lock this switch. The panel explains the reason. **Featured on POS menu** stays independently editable with product update permission. Prepared drinks have no finished-stock balance, reservation or return-to-stock operation. Track ingredients separately until recipes are configured in a future release.
- Turn on **Featured on POS menu** for drinks or existing stocked products. Every active variant has its own tile. The photo field accepts JPEG, PNG and WebP up to 5 MB and 25 megapixels. Edit to replace or clear the photo.
- At POS select the grid beside Current sale. Filter by category and tap once per unit. Continue to use scanning or product search in the same cart. Stocked items remain subject to availability and batch checks.
- Use Reports → Sales by product to see sold and returned quantities. Only posted transactions count toward sales.
- A cashier who holds sales needs permission to resume or discard them. Use Held sales inside POS to search the cashier's eligible carts. Finish or clear the current cart before resuming another. The separate Held sales page remains available for branch oversight.
- Close requires clearing the shift's holds, including older unassigned carts for this branch and cashier. During owner recovery release the terminal so the original cashier can resolve them. Restore missing permissions if necessary.
- In Promotions search by product name or SKU. Each selected product shows its active variants, retail price, discount and promotional price per unit. Checkout still compares eligible discounts.
