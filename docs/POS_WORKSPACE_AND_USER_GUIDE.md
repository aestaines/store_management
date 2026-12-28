# POS Workspace Design and User Guide

> Purpose: preserve the agreed POS redesign decisions as the implementation reference and the basis for the cashier/supervisor user manual.
>
> **Documentation status (14 December 2026):** This guide distinguishes implemented POS behavior from work still in progress. Terminal selection, terminal-aware navigation, desktop/mobile workspace, barcode Enter/Go behavior, and selectable product search fields are implemented and user-verified. Compact digital payment-proof controls remain in progress pending final verification. This guide is operational documentation, not evidence of BIR compliance.

## 1. Goals

The POS should be fast, readable, and practical for cashiers using desktop computers, laptops, tablets, and phones. The cashier should not need browser full-screen mode (F11) or reduced browser zoom just to see the important controls.

The POS workspace should prioritize:
- Fast product lookup and barcode entry.
- Clear cart lines, quantities, prices, and totals.
- Checkout and payment controls that remain easy to reach.
- A clear indication of which terminal the browser session owns.
- Compact payment-proof controls that do not waste vertical space.
- Consistent behavior across devices without weakening server-side authorization.

## 2. Terminal selection and session workflow — Implemented

### Target cashier workflow

1. The cashier signs in normally.
2. The cashier opens POS from the sidebar or enters the POS URL directly.
3. A dedicated **Select POS Terminal** screen appears before the sales workspace.
4. The screen lists active terminals belonging to the user's active/authorized store.
5. Available terminals can be selected. Occupied terminals remain visible but disabled and display **In Use**; where appropriate, show the occupying username.
6. Select the terminal card to connect. A browser session with a live lease resumes its terminal automatically.
7. The server atomically acquires the terminal for that Django browser session.
8. With shift tracking enabled, open your shift and accept the opening balance before selling. If you resume a shift in reconciliation, finish the count or cancel reconciliation before selling.
9. The navbar shows the active terminal beside the logged-in user.
10. Close an active shift before releasing or switching terminals. Finalizing the count releases the terminal. Return to terminal selection from the closing report.

If every terminal is occupied, explain that no terminal is available and do not expose checkout actions. If acquisition fails because another browser wins the race, refresh the availability state and ask the cashier to select an available terminal.

### Terminal readiness and receipt printing

While the selector is visible it checks availability every five seconds. Green cards indicate ready terminals and handovers. Amber indicates occupancy, collection, or a review step. Red indicates an invoice problem. Read the message on the card for the specific reason. The server checks again when connecting.

For businesses with invoice issuance enabled, a missing, expired, invalid or exhausted assignment prevents a new connection. An existing shift can still be recovered for reconciliation. Checking availability does not reserve a number.

**Auto-print** starts with the terminal preference. Change it in the toolbar for your user and terminal in this browser tab. Turning it off leaves **Charge** and manual **Print receipt** available. A charge still records the sale, updates inventory and issues any required invoice. Use test data for trials.

### Collecting cash without opening a shift

Enable shift tracking first. The primary owner can collect from **Cash Drawers** or the POS selector. For delegated work, use the permissions below. A cashier releasing cash needs **Hand cash to a collector during a shift**. Staff cannot request money from their own shift. The primary owner can confirm personal custody.

Assign the employee to the branch. In job position permissions or the individual employee’s exceptions, allow the **POS Terminal** page and choose the actions for their duties.

| Duty | Permissions |
|---|---|
| Receive a shift-close handover | Receive cash collections |
| Process pickups assigned by the owner | Receive cash collections and Collect retained cash and request mid-shift collections |
| Initiate pickups independently from the selector | Both collection permissions plus Open and reserve a POS terminal |

For collection-only personnel, keep **Open and reserve a POS terminal**, checkout and shift actions off. Check inherited grants when using individual exceptions. The primary owner selects **Cash Drawers → Collect cash → Collector**. Only eligible people from the terminal’s branch appear. The source cashier is excluded from staff choices. The owner can still choose **Myself**.

The employee selects the assigned branch and opens the task in **All Applications**. A standalone assignment immediately reserves the terminal, so assign it when the collector is present. The assigned person counts the cash and chooses how much to collect. For a mid-shift transfer, the owner specifies the amount and the employee confirms receipt in **Cash collections** after release. If access is revoked before transfer, the owner can cancel while the money remains in the drawer.

- **Idle terminal** — Choose **Collect cash** for an unleased drawer with a positive retained balance. Reserve it, enter the physical count and the amount to remove, then confirm custody. Explain any difference from the expected count. The next handover uses the remaining cash. No cashier shift is created.
- **Open shift** — Request an amount. Sales continue until the cashier finishes the current sale and accepts the request. Only that terminal pauses. Verify the amount, hand over the cash and confirm the release. Selling resumes on the same shift. A separate collector confirms receipt in **Cash collections**.
- **Interrupted collection** — If the cash is still in the drawer, the collector or owner can reopen the collection and cancel with a reason. The cashier can decline a request or cancel before release. Closing a tab alone does not cancel a reservation.

### Cashier-requested pickup

Give cashiers **Hand cash to a collector during a shift**. They can then choose **Shift # → Request collection**, select the primary owner or a different eligible branch collector and enter an amount. They do not need permission to receive collections. Submitting the request leaves the balance and current cart unchanged. A pending request must be completed or cancelled before closing.

1. The collector opens **All Applications** in the business workspace (staff select their assigned branch), opens **Review cashier request** and chooses **Ready to collect** at the drawer.
2. The cashier finishes or holds the current sale, reviews the collection, pauses selling and confirms the physical handover.
3. Selling resumes. The recipient counts the cash and confirms receipt in **Cash collections**. The owner can still choose personal custody on their own shift.

Cash in, cash out and successful refund payouts close the dialog and show a brief confirmation. Only give a refund to the customer after the payout is recorded. Open **Shift details** for a quick review during checkout.

Use **Shift #** for authorized cash movements, pending cash refunds, X-reading and history. Keep approved refund payouts separate from cash out. Use **Close shift** for reconciliation. X/Z reports list pickups separately from closing collections. A pickup after a Z-reading goes into the next period.

### Terminal occupancy and security rules

- A terminal lease belongs to a specific authenticated user **and** Django browser session, not merely to a username.
- The same account may have multiple browser/device sessions. Each session must acquire its own terminal lease.
- A second browser cannot use a terminal already held by the first browser, even if both browsers belong to the same user.
- One browser session may own only one terminal at a time unless a deliberate, audited switching workflow releases the first lease.
- Occupied terminals stay visible but cannot be selected.
- Inactive terminals are not offered.
- Heartbeats renew the lease. If ownership cannot be confirmed, disable sales actions and require the cashier to reconnect/reacquire.
- The server must validate ownership for checkout and other state-changing POS operations. Hiding or disabling a button in JavaScript is not a security boundary.
- Do not automatically release a lease merely because a tab is refreshed or the browser closes; lease expiry is the fallback for crashes and unexpected disconnections.
- Terminal lease, cashier shift, and business-day/Z-reading closure are separate concepts.

### Current implementation note

The terminal lease foundation, API/server-side guards, dedicated selection gate, and redesigned workspace have been integrated. The user reported **175 tests passed** after terminal integration. Preserve the existing lease services, heartbeat, release, and server-side checks in future work.

## 3. POS navbar — Implemented

After a terminal is acquired, keep the navbar compact and show:
- Active terminal name/code.
- Store/branch where space permits.
- Logged-in user.
- A clear terminal status indicator.
- An explicit release/switch action where authorized.

Do not keep the terminal-selection panel inside the sales workspace after acquisition. The terminal indicator is informational; server-side lease validation remains authoritative.

## 4. Desktop workspace — Implemented

Use the available viewport height (including modern dynamic viewport sizing where supported) and normal browser zoom.

Recommended structure:
- Compact navbar.
- Product search and barcode input near the top.
- Product results/catalog area.
- Cart area with readable product descriptions, quantities, unit prices, and line totals.
- Persistent subtotal, discount, tax, and grand-total summary.
- Checkout/payment actions anchored within the cart area.

The product results and cart items should scroll independently. Avoid unnecessary page-level scrolling. Keep the cart sufficiently wide and tall to make line items easy to inspect. Do not hide essential prices, quantities, or checkout actions to save space.

## 5. Mobile and tablet workspace — Implemented

The POS now uses a dedicated mobile workflow rather than shrinking the desktop layout.

Current behavior:
- Compact top bar with the active terminal and terminal-switch control.
- Search and barcode controls remain accessible in the product view.
- Product results use two columns when the phone width permits and one column on very narrow screens.
- A fixed bottom Cart control displays the current item count and total.
- The Cart control switches to a dedicated cart and checkout view; the control then returns the cashier to product search.
- Tablet landscape uses a side-by-side cart and checkout layout. Tablet portrait uses a vertically flowing layout.
- Checkout and payment actions are reachable from the cart view without returning through the product catalog.
- Mobile cart contents can scroll independently; the cart table has its own horizontal scrolling area where needed.

The user verified the responsive layout and reported that `python manage.py test apps.sales` passed with 132 tests. Continue checking phone portrait/landscape, narrow phones, and tablet orientations when making related changes.

## 6. Product search and barcode entry — Implemented

The user verified selectable All fields, SKU, product name, barcode, brand, and category search. Scanner input remains an exact barcode/SKU lookup independent of the manual search selector.

### Search-field selector

Default search mode: **All fields**.

Allow the cashier to choose:
- All fields
- SKU
- Product name
- Barcode
- Brand
- Category

Manual search should respect the selected field. Partial matching should be useful for product names and other appropriate text fields. Results should display enough information to identify the correct item, such as product name, SKU, barcode, selling price, and available stock where appropriate.

Preserve the current store/branch scope and product eligibility rules. Do not expose products the cashier is not allowed to sell.

### Scanner behavior

A physical barcode scanner (including a Bluetooth scanner paired with a phone) and manual on-screen keyboard entry must both work.

- Scanner input is always interpreted as a barcode, regardless of the manual search-field selector.
- Handle Enter explicitly on the barcode input. Enter/Go must submit the barcode/search value; it must not merely move focus to the next textbox or submit the whole checkout form.
- Provide a visible Search/Add fallback because some mobile keyboards do not expose an Enter key.
- After a successful scan, add the item using existing cart rules and return focus to the barcode input for the next scan.
- Scanning an item already in the cart should update quantity according to existing POS behavior; do not create inconsistent duplicate cart lines.
- Prevent accidental form submission or checkout from the barcode field.

## 7. Split payments and digital payment proof — In Progress

The compact reference/upload/status arrangement has been implemented in stages, including mobile camera/gallery capture and desktop webcam capture. Final cross-device verification is still required.

For each digital split-payment row (GCash, Maya, or bank transfer), place these controls on one horizontal line where screen width permits:
1. Reference-number textbox.
2. Compact image/file-picker icon.
3. Upload-status indicator.

The reference field receives most of the available width. The upload and status controls remain compact. On very narrow phones, adapt without clipping or forcing horizontal scrolling.

### Upload states

- Not uploaded / required: visible warning or X state.
- Uploading: progress state.
- Successfully uploaded: green check state.
- Upload error: clear error state and retry option.
- Uploaded image: allow preview and replacement.

A green check means the proof image was successfully uploaded; it does **not** mean the payment has been verified or approved.

### Payment-proof rules

- Respect the store's `require_digital_payment_proof` setting.
- If proof is required, every digital split-payment component must have its own successfully uploaded proof before checkout.
- Each digital payment retains its own reference number and proof association.
- Cash payments do not require digital payment proof.
- If proof is not required for the store, do not force an upload.
- Keep the existing private storage and proof-verification workflow. Do not expose private proof files through public media URLs.

## 8. Cashier quick guide — Current workflow

### Start a POS session
1. Sign in with your assigned account.
2. Open **POS**.
3. Select an available terminal.
4. Confirm **Start POS**.
5. Check that the correct terminal appears in the navbar before accepting a sale.

### Find and add products
1. Leave search mode at **All fields** for ordinary lookup, or choose SKU, Product name, Barcode, Brand, or Category for a targeted search.
2. Type a search value and press Enter/Go or use the visible Search/Add control.
3. For a barcode scanner, scan the product barcode. Scanner input is treated as a barcode regardless of the selected manual search mode.
4. Confirm the product and price in the cart.
5. Repeat for additional items.

### Review the cart
1. Confirm item descriptions and quantities.
2. Adjust quantities using the existing POS controls.
3. Review discounts, tax, subtotal, and grand total.
4. Confirm the amount due before payment.

### Accept split payments
1. Choose the required payment methods and enter each amount.
2. For GCash, Maya, or bank transfer, enter the reference number.
3. If the store requires proof, use the image icon to upload the proof for that specific digital payment.
4. Wait for the successful-upload check before checkout.
5. Remember that upload success is not payment approval; verification follows the separate authorized workflow.
6. Confirm that the split-payment amounts reconcile to the amount due, then complete checkout.

### Finish or leave the terminal
1. Complete checkout and follow the existing receipt/printing workflow.
2. When finished, use the explicit terminal release action.
3. Do not assume logging out, closing a tab, or losing connectivity immediately releases a lease; an expired lease may remain occupied until its timeout.

> The final cashier manual must be updated to match the actual implemented controls and labels. Do not instruct users to follow steps that have not shipped.

## 9. Acceptance and regression checklist

### Terminal workflow
- [ ] Sidebar and direct-URL entry both show the terminal gate.
- [ ] Available/default terminal preselection behaves consistently.
- [ ] Occupied terminal remains visible and disabled.
- [ ] Two browser sessions cannot acquire the same terminal.
- [ ] Same user in separate sessions can acquire different terminals.
- [ ] One session cannot silently acquire a second terminal.
- [ ] Lease heartbeat, expiry, reconnect, release, and switching are safe.
- [ ] Checkout is rejected server-side without valid ownership.

### Workspace and devices
- [ ] Desktop/laptop fits at normal zoom without requiring F11.
- [ ] Cart lines and totals remain readable.
- [ ] Product and cart areas scroll independently.
- [ ] Phone portrait/landscape and tablet layouts have no horizontal overflow.
- [ ] Mobile cart and checkout remain easy to reach.
- [ ] Active terminal is visible in the navbar.

### Search and barcode
- [ ] All fields is the default.
- [ ] SKU, product name, barcode, brand, and category searches work.
- [ ] Manual Enter/Go submits instead of moving focus unexpectedly.
- [ ] Visible Search/Add fallback works on mobile keyboards.
- [ ] Physical and Bluetooth barcode scanners work.
- [ ] Scanner input is always treated as barcode.
- [ ] Focus returns to barcode input after successful scan.
- [ ] Existing cart quantity/duplicate-line rules remain correct.

### Payment proof and checkout
- [ ] Reference, upload control, and status share a compact row where possible.
- [ ] Not-uploaded, uploading, uploaded, and error states are clear.
- [ ] Preview/replacement works.
- [ ] Proof-required stores enforce a separate proof for every digital split payment.
- [ ] Proof-optional stores do not force upload.
- [ ] Cash does not require proof.
- [ ] Upload success is not confused with payment verification.
- [ ] Checkout, held sales, discounts, returns, receipts, and permissions regressions are tested.

## 10. Related backlog items

- ENH-305 — Dedicated terminal selection gate.
- ENH-306 — Active terminal in navbar.
- ENH-307 — Full-height desktop POS workspace.
- ENH-308 — Responsive mobile/tablet POS.
- ENH-309 — Mobile Enter/Go and barcode submission.
- ENH-310 — Selectable product search fields.
- ENH-311 — Compact split-payment reference and proof controls.
- ENH-312 — Cross-device QA and documentation.

Related existing roadmap items include ENH-281 to ENH-292 (BIR/invoice and receipt work), ENH-293 to ENH-298 (X/Z readings and cashier/day closing), and ENH-299 to ENH-304 (customer portal and loyalty).


## 11. Shift and bank reconciliation acceptance

Use a test business, an empty terminal with shift tracking enabled and a product whose final price is ₱10.00. Start with no previous float or unclosed reporting period. The following example assumes an exact cash payment and no refunds or other drawer movements. Use simulated slip and statement references in the test environment.

| Step | Action | Expected result |
|---|---|---|
| 1 | Sign in as the primary owner, choose the branch and terminal, and open with ₱500.00. | The opening balance is ₱500.00. |
| 2 | Complete a ₱10.00 cash sale. Save an X-reading under Cash Drawers → X / Z readings. | Sales are ₱10.00. The shift remains open. |
| 3 | Begin closing, then cancel once and resume closing. | Selling pauses during reconciliation. Canceling restores the same shift. |
| 4 | Count ₱510.00, retain ₱100.00 and choose your own name marked “myself · owner”. Review and finalize. | Variance is zero. Personal custody of ₱410.00 is confirmed immediately. The terminal is released. |
| 5 | Open Cash Drawers → Reconciliation history and filter by the closing date. | The shift appears on the local closing date. Both endpoints of a date range include the entire day. |
| 6 | Finalize the Z-reading. | The report shows ₱410.00 collected and ₱100.00 retained. No new sale can be charged to that closed shift. |
| 7 | Open Cash Drawers → Cash deposits, select the collection and record a ₱410.00 slip. | The collection moves from Available to Awaiting bank. A second submission cannot reuse it. |
| 8 | Compare the slip with a ₱410.00 credit using a statement reference and posting date. | The deposit becomes Reconciled. A second comparison cannot change the match. |
| 9 | Acquire the terminal again and accept the retained cash without adding a float. | Opening cash is ₱100.00. The previous Z-reading remains unchanged. |

### Exceptions to check

- **Staff handoff.** A staff cashier must select another authorized recipient. A pending collection does not prevent the next shift from opening. The owner can see every branch in the selected business.
- **Collection difference.** Record a short count and explain it. The recipient submits a recount, or the cashier submits it if the owner received the cash. The owner can return it with a reason or approve it. Only the approved positive recount becomes available for deposit.
- **Bank difference.** Enter the full statement credit and a note. A mismatch remains under Differences. Verify the statement before another comparison. Each comparison remains visible. An unchecked incorrect slip can be voided with a reason, releasing its collections.
- **Duplicate submissions.** In two tabs, attempt to record the same collection, then try matching the same deposit twice. Refresh after the first success. There should be one allocation and one final match.

Bank reconciliation records a manual comparison. It does not send funds or connect to a bank. Keep UI acceptance separate from automated test results.

## Outstanding cash

As the primary owner, go to **Cash Drawers → Outstanding cash** or open the report from **Cash deposits**. The report covers the selected business. Choose a branch and refresh, then select a status card to filter the list. Cards show totals for the selected branch scope, grouped by currency symbol. The CSV includes every page of the filtered list.

| Status | Amount shown | Next step |
|---|---|---|
| Awaiting receipt | Cash released to the recipient | Ask the recipient to confirm the count. |
| Collection under review | Expected collection | Check the signed difference and open the investigation. |
| Ready to deposit | Matched receipt or approved positive recount | Record a deposit slip. |
| Awaiting bank | Full slip amount | Compare the deposit against the statement. |
| Bank difference | Full slip amount | Check the latest credit and signed difference before recording a correction. |

Age is measured in local calendar days since the collection was released or the deposit was recorded. A deposit replaces the collections on that slip. Voiding an unchecked slip restores the collections to the available balance. A matched deposit leaves this report. For retained cash and transfers still in progress, use **Cash Drawers**.

## Terminal cash limits

The primary owner can open **Cash Drawers → Cash limits** on each terminal. A terminal has no limits until saved. Turn on shift tracking and enter three positive amounts in increasing order. For example, use ₱10,000 to notify the owner, ₱15,000 to recommend collection and ₱20,000 for urgent collection. These are examples only. To pause alerts, uncheck **Enable cash alerts** and save the existing amounts.

The owner’s business workspace shows alerts across branches. **Cash Drawers** respects the selected branch. While either page is visible, the alert list checks every 30 seconds. Refresh the page to update the underlying terminal cards. Alerts are in-app only. They show the highest threshold reached, including exact matches, and clear below the first threshold.

Open drawers use expected cash from the shift reading. Closed drawers use the latest retained or verified balance. Use **Request collection** during an open shift or **Collect cash** for retained funds. **View collection** opens an existing request. The collection page checks eligibility again. An alert alone never blocks checkout or reserves a drawer.


## Shift and drawer history

Use **Shift # → Shift details** during checkout for the current shift and up to three recent closed shifts. **View shift & drawer history** opens a separate tab filtered to the terminal. Keeping the sales tab open preserves the cart. Normal terminal lease and session rules still apply.

**All Applications → Shift & drawer history** is available without acquiring a terminal. Owners can also open it from **Cash Drawers**. Each drawer card previews the latest three shifts, including any open shift. Use **View all shifts** to see older entries.

- **Shifts** uses opening dates. Filter by status, terminal and shift number. Expand a closed shift's summary or follow **Events** to see the activity for that shift across all dates.
- **Drawer events** uses event dates. Filter by activity, terminal or shift number. Select a shift number to open the corresponding shift. The embedded table on Cash Drawers follows the branch selector. Its pagination is independent of the terminal cards.
- Both tables show newest first and offer 10, 25, 50 or 100 rows. Date ranges include both endpoints in local time. The original **Reconciliation history** still filters by closing date.

The primary owner can filter across the selected business. In the POS Terminal permission editor, **View all shifts and drawer events in the selected branch** gives reviewers read-only access, including operator and cashier filters. It can be granted without reserving a terminal. Cashiers with POS access and **View X-reading and shift history** see their own shifts and only their own actions on those shifts unless granted branch review access.

## Live POS

Open **All Applications → Live POS** to monitor terminals without reserving one. The primary owner can also open it from **Cash Drawers** and filter by branch. Personnel with **View all shifts and drawer events in the selected branch** can monitor only that branch. Personal shift history access alone does not grant monitoring access.

The totals cover all terminals in the selection, including inactive terminals. Each page shows up to 25. Open shifts include shifts in reconciliation. Active collections include requests awaiting acceptance and pickups in progress. A collection can involve a closed drawer, so the counts can overlap.

Cash sales and expected cash cover each open shift, including overnight shifts. Expected cash starts with opening cash, adds cash sales and cash in, then subtracts cash out, refunds and completed pickups. A dash means there is no open shift. Check **Cash Drawers** for retained balances. Select the terminal for shift history or the shift number for its drawer events.

The visible page checks for changes every 15 seconds. Check the update time if a connection fails. Use **Refresh** to retry immediately. Reload after switching workspaces.

## Sales & alerts

The primary owner can open **All Applications → Live POS → Sales & alerts** without starting a shift. Select a branch and choose **Apply**, then group by branch, terminal or cashier. The selection applies to the whole report. The visible tab refreshes every 15 seconds.

- **Transactions** counts each POS sale once, including sales later returned. The report uses the configured local day (default Asia/Manila) across shifts. Payments show the amounts applied at checkout before returns, excluding change.
- **Net sales** subtracts returns recorded today from today's sales after discounts. A return against an older sale can make today's net negative. It is assigned to the original cashier and terminal. Separate currency symbols have separate totals.
- **Operational alerts** include shifts open for at least 12 hours, today's nonzero closing variances, active collection requests and pickups, pending receipts and unresolved collection differences. The collection queue links cover the business. Alerts are advisory and do not pause checkout.
- For businesses using invoice allocation, the report shows sales invoice ranges reaching their configured thresholds and exhausted ranges without a current active replacement at that scope. Business-wide series are shared across branches. These alerts track number supply. The terminal's checkout preflight still checks invoice eligibility.
