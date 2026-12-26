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
| Sales and POS | Run connected acceptance across checkout, held sales, proof review and partial returns |
| Payment and invoicing | Invoice series administration, readings and closing |
| Purchasing | Reconcile branch receipts, supplier payments, returns and credits across the full store cycle |
| Customers and promotions | Customer records, promotions, activation and eligibility |
| Expenses and reporting | Expense recording, branch reports, financial visibility and exports |

These are integration targets. Existing legacy pages can have different permissions. Test the menu, direct requests, data scope, writes, exports and revocation for each workflow before enabling it in the new launcher.

## Sales workspace

Use a local development database with the business workspace enabled and a subscription covering Sales and its dependencies. Set `ERP_STORE_SALES_READ_ENABLED=true` and restart Django. Preview `python manage.py sync_operational_capabilities`, review the additions and repeat with `--apply`. Run `python manage.py prepare_store_sales` and review the database and proposed changes before repeating with `--apply`. Expect five pages and seventeen actions. Neither command assigns permissions. Resolve missing registry entries or retained grants before activation.

In Position permissions grant the page and its basic view action together. Use a test position. Check both the sidebar and cards after selecting the branch.

| Page | Basic access | Additional permission |
| --- | --- | --- |
| Transactions | Own sales and line items | Include other cashiers at this branch |
| Held sales | Own labels and locations | Include other cashiers at this branch |
| Sales returns | Own requests and posted returns | Request returns, review branch requests or view other processed returns |
| Payment verification | Status of own uploads linked to sales | Include other uploaders, view images and references, verify or reject |
| Invoice series | Owner only, business and selected branch ranges | None |

Verify a second cashier's transaction is hidden and its detail URL returns 404 until the branch permission is added. Switch branches and verify the old receipt is inaccessible. Revoke basic access and confirm direct requests are denied even with branch access.

While enabled, these five pages replace legacy views for all users. Payment proof images and decisions need separate grants. Invoice series maintenance is still unavailable on these routes. POS checkout and receipt printing follow the POS feature flag. Keep the pilot off in live stores. Set the flag to false and restart to restore the legacy routes. Definitions and grants remain stored.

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

With both Sales and POS enabled, preview and apply sync_operational_capabilities, then preview and apply prepare_store_sales. The Sales registry now contains five pages and seventeen actions. The commands do not assign grants.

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

Apply sales migration 0010 before opening the updated workspace. With the business workspace and Sales read flags enabled, preview and apply sync_operational_capabilities and prepare_store_sales. Expect five pages and seventeen actions. No new position grants are assigned.

1. Give a clerk Transactions view, Sales returns view and Request returns. Use Transactions branch access only if the clerk should initiate returns for other cashiers.
2. Open Sales returns → Return requests. Find an eligible receipt, enter quantities and conditions, specify the reason and refund method, then submit. Verify no stock movement or posted refund yet.
3. Give a different reviewer Sales returns view and Approve or reject. This grant includes pending requests across the selected branch. Viewing other completed decisions requires branch visibility. A requester cannot approve or reject their own request, including an owner.
4. Compare the receipt, items, reason and refund total. Reject with a reason and verify no inventory or refund changes. Submit a fresh request, approve and verify exactly one posted return. Damaged items must stay out of stock.
5. Verify revoked access, stale tabs, repeat submission, repeat approval and sibling branch receipts are blocked. Test partial returns and the final remaining quantity.
6. Approval records the refund and applies selected restocking. The operator must issue payment separately. No external payment is sent.

### Payment proof review

The reviewed Sales workspace requires both business workspace and Sales read flags. Re-run the Sales preparation steps after synchronizing the action registry. The list contains only proofs linked to payments in the selected branch. Unattached uploads stay private.

| Test position | Payment verification grants | Expected result |
|---|---|---|
| Cashier | View your payment proof statuses | Own status only, no file or reference |
| Branch auditor | View, include other uploaders, view private proof images | Read the proof and reference without changing status |
| Verifier | Auditor grants and Verify | Verify a matching proof uploaded by a different cashier |
| Exception reviewer | Auditor grants and Reject | Reject with a required reason |
| Supervisor | All five grants | Both decisions, excluding own sales and uploads |

1. Complete a GCash, Maya or bank transfer sale with a screenshot. Check the status from the cashier's account.
2. Open Payment verification from a separate reviewer account. Check the branch, receipt, amount, reference and private image. Verify only after checking the actual payment independently. This records a review, not a funds transfer or provider confirmation.
3. Reject a second proof with a reason. Verify that the reviewer, time and reason appear after reload. Decisions do not reverse a sale, restore inventory or send money.
4. Revoke image permission, change branch or reopen a decided record in a stale tab. Verify that a second decision cannot be recorded. Check missing images and mismatched amounts cannot be verified.

## First product acceptance cycle

Use one test business, two branches, two staff accounts and a second business as the isolation control. Record receipt, stock movement, return and approval identifiers at each checkpoint. The following is a release checklist, including workflows still awaiting integration.

- [ ] Set up subscription, positions, branches, warehouse codes, POS terminals and invoice series. Verify code uniqueness in the intended scope.
- [ ] Create a supplier, approve a purchase order for 12 units, receive 10, return 1 to the supplier and reconcile the outstanding order and supplier balance.
- [ ] Transfer 2 units to the second branch. Count stock and reconcile movements. With zero opening stock, expect 7 and 2 units before sales.
- [ ] Hold a two-unit sale, resume and charge once. Test cash and digital tender on separate receipts. Verify the proof for a digital sale and reconcile the till.
- [ ] Return one resellable unit with independent approval. For the two-unit sale alone, expect 6 units in the selling branch after the return. Reconcile extra test receipts separately.
- [ ] Verify discounts, customer balances, expiration restrictions, expenses, sales reports, X/Z readings and close. Reconcile cash, digital payments, refunds, tax, inventory valuation and exports.
- [ ] Repeat denied operations as a restricted clerk and after switching business. Confirm the other business's records and totals never change.

## Test maintenance

Run focused tests during development. Keep the full MySQL and browser checks for the integrated branch, including migrations and access control. For example, from the project root in PowerShell run:

```powershell
python manage.py test apps.core.test_store_pos.StorePosTests.test_store_cycle_receiving_to_verified_sale_and_partial_return --keepdb
python manage.py test apps.core.test_store_sales apps.core.test_store_pos --keepdb
python manage.py test apps.sales.tests --tag legacy_sales --keepdb
```

The first test covers purchasing and stock transfers through services and the sale, proof and return through Django requests. It does not test the purchasing screens or authorize staff for those operations. It verifies that the movement ledger reconciles at both locations after a partial customer refund.

The four role-based payment proof suites cover the fallback routes when Sales workspace is off. They are tagged separately because their cross-store expectations must never be used as acceptance criteria for the workspace. Retire them only when the corresponding fallback is removed. A full run includes both modes. A passing smoke run does not certify the complete purchasing-to-close cycle.

## Suppliers, purchase orders and receiving

Use the development database with ERP_BUSINESS_WORKSPACE_ENABLED and ERP_STORE_PURCHASING_ENABLED set to true. Restart Django after setting the flags. The subscription needs Suppliers for supplier records and Purchases with its dependencies for orders. Select a branch with an active warehouse.

```powershell
python manage.py sync_operational_capabilities
python manage.py sync_operational_capabilities --apply
python manage.py prepare_store_suppliers
python manage.py prepare_store_suppliers --apply
python manage.py prepare_store_purchases
python manage.py prepare_store_purchases --apply
```

Check the target database and each preview before applying. Expect one supplier page with seven actions and five purchasing pages with fourteen actions. These commands assign no staff permissions.

| Position | Suggested access under Store Management → Purchasing |
|---|---|
| Supplier coordinator | Suppliers view, add, edit and status |
| Buyer | Purchase orders view, create, edit and submit. Assign cancellation separately. |
| Approver | Purchase orders view and Purchase approvals approve |
| Receiver | Purchase orders view and Receiving view and receive |
| Receiving auditor | Receiving view only |

Suppliers belong to the business. Purchase orders and goods receipts belong to the selected branch. Buyers can look up active supplier names and product SKUs without permission to change supplier or product records. Order viewing includes costs. Receiving view alone lists posted deliveries without costs.

1. Add a supplier. Confirm it appears at another branch of the same business and stays hidden in another business. Verify that editing cannot change status and an open order prevents deactivation.
2. In Purchase orders create a draft with an active SKU and a destination warehouse. Edit quantities and submit. The order creator, draft editors and submitter cannot approve the order.
3. As a separate approver, open the pending order from Purchase orders and approve it. Verify the stock balance has not changed.
4. As a receiver, open the approved purchase order and choose Receive goods. Record part of the delivery, check the receipt and stock movement, then receive the remaining units. A stale submission must not post stock again.
5. Revoke the receive grant. Check an already open form cannot post. Switch branch and check the old order and receipt are inaccessible.


## Purchasing settlement and revision

Keep the existing purchasing flag enabled in development. Repeat both preparation commands after syncing capabilities. Review the proposed changes before applying them. Check the following grants in the unified editor.

| Page | Grants and checks |
|---|---|
| Suppliers | Add catalogue viewing to see product costs. Assign link and unlink separately. Removing a link leaves the product and historical orders intact. |
| Purchase orders | Grant print or revise separately. Return a pending or approved order to draft before any goods arrive. Confirm approval is cleared and a fresh independent approval is required. |
| Purchase payments | View branch order balances and history. Grant record separately. A payment records funds already paid outside the ERP. |
| Purchase returns | View returns and credits. Add create and Purchase orders view to return received goods. Select one order line and batch per submission. |

### Reconciliation exercise

1. Order four units at 5.00 each. Apply a 4.00 discount and 10% tax. Receive all four and confirm the balance is 17.60.
2. Return one unit from the receiving warehouse. Confirm one stock deduction, a 4.40 supplier credit and 13.20 due. Replaying the old form must fail.
3. Record 5.00 against the order. Check the payment history and remaining order balance of 8.20. Revoke record access and confirm the same user can still view the balance.
4. Switch branches. The order, payment details and return must disappear. Confirm another business's SKU cannot be linked to a supplier.
5. Reject overpayments and returns above received or available stock. For a settled order, a subsequent return creates a credit balance, without issuing cash.

The payment page shows branch orders only. Unallocated legacy payments are excluded from those figures. The server also checks the overall supplier balance before posting, so the amount available to pay may be lower than the order balance. Return credits use remaining receipt value, including discounts and tax, allocated in proportion to original line costs.

## Customers

Enable ERP_STORE_CUSTOMERS_ENABLED and ERP_BUSINESS_WORKSPACE_ENABLED in local development. Keep the reviewed POS enabled for customer search. Preview sync_operational_capabilities and prepare_store_customers, applying each with --apply after reviewing its output. Expect one page and six actions. The plan must include Customers.

1. Grant the Customers page and View business customers. Open Store Management → Sales → Customers. Check search and status filters. Verify another business's customers are absent. Check another authorized branch in the same business shares the directory.
2. Add customer contacts creates active customers at zero discount. Edit customer contacts permits contact changes only. Verify that editing a phone preserves existing discounts and eligibility.
3. Add Set standing discounts or Manage statutory and BNPC verification to an editor. Verify the corresponding fields appear independently. Revoke the grant with an edit tab open and verify the old form cannot change those fields.
4. Activate or deactivate customers controls a separate button on the profile. Resolve held sales before deactivation. Verify inactive customers disappear from POS lookup.
5. Test a cashier with POS customer selection and no Customers page. Verify masked lookup is available and the directory is denied. Customer sales history is excluded from this directory. Use authorized Sales transactions to review sales.
