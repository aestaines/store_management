# Store Management permissions and acceptance

## Scope for the first branch

The business owner assigns defaults under **Organization Management → Job Positions → Position permissions**. Select the correct business and position first. A position change affects everyone assigned to that position. Use a dedicated test position for a single clerk, or use the personnel page and action exceptions where appropriate.

A page controls entry. An action controls an operation on that page. Both are required on the reviewed inventory routes. Staff must also have an active branch assignment, an eligible position and an entitled, active subscription with the necessary setup. The business needs Catalog and Inventory, plus an active warehouse in the branch. A subscription upgrade alone does not assign staff access.

| Area | Page access | Actions to assign | Current behavior |
|---|---|---|---|
| Overview | Dashboard | Dashboard page permission | Branch landing page |
| Catalog | Products | View products | Browse products. Assign create, update, cost and status permissions separately. |
| Inventory | Stock overview | View stock | Read quantities |
| Inventory | Stock movements | View stock movements | Read movement history for the selected branch |
| Inventory | Stock adjustments | Adjust stock | Post a correction with a reason. This changes real stock. |
| Inventory | Stock transfers | View stock transfers | List and inspect transfers involving the selected branch with both locations authorized |
| Inventory | Stock counts | View stock counts | List and inspect counts at the selected branch |
| Inventory | Expiration tracking | View expiration tracking | Review dated batches |
| Inventory | Expiration tracking | View expiration tracking and Export expiration records | Download the filtered report |

Keep the view permission for each workflow. **Create stock transfer** immediately moves stock from the selected branch to an authorized location in the same business. **Create stock count** starts a physical count. **Save counted quantities** allows entry without changing stock. The combined Save and apply button requires both **Save counted quantities** and **Apply stock count**. **Cancel stock count** closes the count without changing stock. No new administrator delegation is included.

## Local installation

Use the development database only. Keep your existing Dashboard, Catalog and Stock overview configuration. The preparation command checks for a local MySQL or MariaDB host, development or test mode and debug mode before it writes. Never enable debug on a production server.

Run from the project directory in the same PowerShell session as the development server.

```powershell
$env:ERP_BUSINESS_WORKSPACE_ENABLED = "true"
$env:ERP_INVENTORY_OVERVIEW_PILOT_ENABLED = "true"
$env:ERP_STORE_INVENTORY_ENABLED = "true"
python manage.py check
python manage.py prepare_store_inventory
```

If the command reports missing page or action definitions, preview the relevant registry sync with `python manage.py sync_page_registry` or `python manage.py sync_operational_capabilities`. Review any unrelated registry changes before using the corresponding command with `--apply`. Then repeat the preparation preview. If a retained grant is reported, review its holders before activation. Do not delete grants as a workaround.

Check the database name and expected changes. Activation is global on that database. It enables up to five pages and eleven action definitions without assigning positions, modifying subscriptions or posting inventory. Existing active grants still apply.

```powershell
python manage.py prepare_store_inventory --apply
python manage.py runserver
```

To return to the previous route behavior, set `ERP_STORE_INVENTORY_ENABLED` to `false` and restart. This restores older inventory handlers and their permission checks. It does not undo registry changes or inventory transactions.

## Staff test

1. Use the owner account to save **Stock movements** on **Page access**. Leave its action unchecked. Check that the test clerk cannot open the page.
2. Save **View stock movements** under **Actions**. Refresh the clerk session on the same branch. Open **Store Management → Inventory → Stock movements**. Save that URL.
3. Remove the action and refresh the URL. Expect access denied and no menu link. Restore the action and remove the page. Expect the same outcome.
4. Repeat with **Expiration tracking**. With view alone the report opens and export is unavailable. Grant export as well and check CSV, Excel and PDF. Revoke view and verify exports stop working.
5. Use a test branch with disposable stock for adjustments. Switch branches in a second tab before submitting an old form. Verify rejection and unchanged stock. Submit a fresh correction and verify the quantity and movement record.
6. Confirm that view-only staff can inspect transfers and counts without creating them. Add transfer creation on a test branch and move one unit. Check the two location balances and the ledger.
7. Start a count and grant only view and save to the clerk. Check that saving preserves the stock balance. Test apply and cancel with different counts and separate grants. Switch businesses and verify the previous branch and its inventory disappear.

## Remaining work in the Store Management launcher

| Area | Next workflows to connect and test |
|---|---|
| Sales and POS | Terminal acquisition, checkout, transactions, held sales, sales returns and approvals |
| Payment and invoicing | Payment proof review and files, invoice series administration, readings and closing |
| Purchasing | Suppliers, purchase orders, approval, receiving and purchase returns |
| Customers and promotions | Customer records, promotions, activation and eligibility |
| Expenses and reporting | Expense recording, branch reports, financial visibility and exports |

These are integration targets. Existing legacy pages can have different permissions. Test the menu, direct requests, data scope, writes, exports and revocation for each workflow before enabling it in the new launcher.

## Sales workspace

Use a local development database with the business workspace enabled and a subscription covering Sales and its dependencies. Set `ERP_STORE_SALES_READ_ENABLED=true` and restart Django. Preview `python manage.py sync_operational_capabilities`, review the additions and repeat with `--apply`. Run `python manage.py prepare_store_sales` and review the database and proposed changes before repeating with `--apply`. Expect five pages and fourteen actions. Neither command assigns permissions. Resolve missing registry entries or retained grants before activation.

In Position permissions grant the page and its basic view action together. Use a test position. Check both the sidebar and cards after selecting the branch.

| Page | Basic access | Additional permission |
| --- | --- | --- |
| Transactions | Own sales and line items | Include other cashiers at this branch |
| Held sales | Own labels and locations | Include other cashiers at this branch |
| Sales returns | Own requests and posted returns | Request returns, review branch requests or view other processed returns |
| Payment verification | Status of own uploads linked to sales | Include other uploaders at this branch |
| Invoice series | Owner only, business and selected branch ranges | None |

Verify a second cashier's transaction is hidden and its detail URL returns 404 until the branch permission is added. Switch branches and verify the old receipt is inaccessible. Revoke basic access and confirm direct requests are denied even with branch access.

While enabled, these five pages replace legacy views for all users. Payment proof decisions, proof images and invoice series maintenance are unavailable on those routes. POS checkout and receipt printing follow the POS feature flag. Keep the pilot off in live stores. Set the flag to false and restart to restore the legacy routes. Definitions and grants remain stored.

## Selected-business communications

Open Mail and chat from All Applications. With the business workspace enabled it opens that business's inbox directly. Change business only from the workspace. No branch is required for the owner's inbox. Verify that links, posts, unread counts, recipient searches and attachments from a previous business are unavailable after switching, even when the same person owns both businesses. Platform announcements keep their separate permissions.

## Primary-branch POS pilot

Use a development database with test stock only. This pilot uses the actual sale, payment and inventory services. Enable ERP_BUSINESS_WORKSPACE_ENABLED, ERP_UNIFIED_PERMISSIONS_ENABLED, ERP_STORE_SALES_READ_ENABLED and ERP_STORE_POS_ENABLED in the local environment and restart Django. Keep the Sales read pilot setup in place. Run the following commands, reviewing each preview before applying.

```powershell
python manage.py sync_operational_capabilities
python manage.py sync_operational_capabilities --apply
python manage.py prepare_store_pos
python manage.py prepare_store_pos --apply
```

Expect one page and five actions. No grants are assigned. Confirm the subscription covers POS, Sales, Inventory and Catalog. The operator must select their assigned active primary branch, with one active default warehouse and an active POS terminal.

1. In Position permissions open Store Management, POS, POS Terminal. Grant only Open and reserve a POS terminal. Confirm the cashier can acquire a terminal and preview a walk-in sale but cannot charge. Opening the terminal reserves it for that session.
2. Grant Charge sales and print own receipts separately. Reload POS, acquire a terminal and make a test cash sale. Verify the receipt, stock and transaction. Retrying the same checkout key should produce only one sale.
3. Remove the checkout permission and verify an open tab cannot charge. Switching away and back requires reloading POS. Release the terminal before switching branches.
4. Customer selection, manual discounts and wholesale pricing each require separate grants. Held carts require separate permissions. Sales permissions remain separate. To restore previous POS routing set ERP_STORE_POS_ENABLED=false and restart. Saved grants and completed transactions remain.

## Held sales in the POS pilot

With both Sales and POS enabled, preview and apply sync_operational_capabilities, then preview and apply prepare_store_sales. The Sales registry now contains five pages and fourteen actions. The commands do not assign grants.

Under Sales → Held sales, grant View own held sales and select Hold, Resume and Discard individually. These actions also require POS Terminal access on the assigned primary branch. Branch-wide visibility is read-only for another cashier’s carts.

- Hold a walk-in cart at an acquired terminal. POS opens a fresh cart while stock remains reserved.
- In Held sales, resume the cart. Confirm that updating it replaces its reservation. Clearing the working cart leaves the original on hold.
- Charge with checkout permission and verify that the reservation is consumed once. Verify that reusing the same checkout key does not create a second transaction.
- Discard a separate cart after confirmation. Verify stock is released without a sale. Check that a stale tab cannot discard or overwrite a newer edit.

### POS pricing and customer checks

Use the same preparation commands above after pulling this update. Keep the existing POS flags enabled.

- With Open and Charge alone, confirm walk-in retail checkout still works and no customer, wholesale or manual discount controls are available.
- Include Customers in the plan and grant Search and attach business customers. Search by name or phone. Confirm only active customers of the current business appear. Verify the standing retail discount in preview and receipt totals. Removing the customer should recalculate the sale.
- Grant Apply manual discounts. Test percentage and fixed amounts. The largest eligible discount wins per line. A standing discount never stacks with a promotion, BNPC or manual discount.
- Grant Use wholesale prices. Confirm wholesale pricing uses the configured wholesale price with retail fallback. Standing retail discounts should no longer apply.
- Hold a discounted wholesale cart, revoke either pricing grant and verify the old tab cannot complete it. Restore access and resume the cart. Remove customer access and check lookup, receipt and checkout restrictions on a named sale.

### Sales returns and independent review

Apply sales migration 0010 before opening the updated workspace. With the business workspace and Sales read flags enabled, preview and apply sync_operational_capabilities and prepare_store_sales. Expect five pages and fourteen actions. No new position grants are assigned.

1. Give a clerk Transactions view, Sales returns view and Request returns. Use Transactions branch access only if the clerk should initiate returns for other cashiers.
2. Open Sales returns → Return requests. Find an eligible receipt, enter quantities and conditions, specify the reason and refund method, then submit. Verify no stock movement or posted refund yet.
3. Give a different reviewer Sales returns view and Approve or reject. This grant includes pending requests across the selected branch. Viewing other completed decisions requires branch visibility. A requester cannot approve or reject their own request, including an owner.
4. Compare the receipt, items, reason and refund total. Reject with a reason and verify no inventory or refund changes. Submit a fresh request, approve and verify exactly one posted return. Damaged items must stay out of stock.
5. Verify revoked access, stale tabs, repeat submission, repeat approval and sibling branch receipts are blocked. Test partial returns and the final remaining quantity.
6. Approval records the refund and applies selected restocking. The operator must issue payment separately. No external payment is sent.
