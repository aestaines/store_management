# Sales and POS workspace checks

Use a test branch in each business. Keep the original receipt number, terminal, stock quantities and business code for each sale. Confirm the top bar and terminal belong to the intended business before checkout.

| Page | Review |
| --- | --- |
| Sales transactions | Search receipt, customer, SKU or product. Filter by terminal, status, price type, payment method and local date. Branch-wide access adds cashier selection. |
| Transaction details | View receipt requires the original cashier and current POS checkout access. A named customer also requires customer selection permission. Opening a receipt does not repeat checkout. |
| Held sales | Search by label and filter by location, price type and date. Branch-wide viewers can filter by cashier. Only the original cashier with the applicable grant may resume or discard. |
| Return requests | Use Find receipt to start a new request. Filter existing requests by receipt, submitted date and decision. A different authorized user must approve. |
| Posted returns | Filter by refund method, posted date and, with branch-wide access, processor. Inspect the original receipt and refund. |
| Payment proofs | Filter by receipt, status, method and upload date. List access does not include evidence or private references. |
| Invoice series | Review scope, terminal and remaining numbers. Remaining is the inclusive numeric range from Next to End. Draft setup does not activate a series. |

## Stock and isolation

With movement access, compare the sales and return detail checks to the warehouse ledger. The checks compare net base units per variant for the document, excluding quantities that were not restocked. They do not change inventory or validate batch assignments. The movement shortcut searches the reference text at the relevant location.

Switch businesses and check that old transaction links are unavailable. Revoke movement and checkout grants independently to verify the posting and receipt controls disappear. Verify that both endpoints still reject unauthorized requests.
