# Purchasing workspace review

Select the business and branch before testing. Use a supplier with two orders, one partially received and one fully received. Include a second branch with a similarly named location.

| Page | Search and filters | Expected result |
| --- | --- | --- |
| Suppliers | Contact details, active status, payment terms, balance owing | Business-wide suppliers. The business balance filter requires supplier payment access and includes unallocated payments. |
| Purchase orders | Number, supplier, SKU or product, status, location, supplier and order dates | Only the selected branch. Multiple matching items must produce one order row. |
| Receiving | Receipt, order, supplier, product, SKU or batch, location and receipt dates | Dates include the full local day. |
| Purchase returns | Number, supplier, product, SKU or reason, location and return dates | Stock quantities are negative in the ledger. |
| Supplier payments | Order, supplier, location, order dates, payment due, settled or credit | Branch order balances use receipts less payments and credits. Unallocated payments are excluded. |
| Return goods | Order, supplier, location and order dates | Select an eligible received order to start the return. |

## Inventory posting

With Stock movements access, open a receipt and a return for an active location. Compare the signed sum of base units per variant against the document. The check uses document type, ID, movement type and location. The link searches by reference at that location, so other matching text may also appear. This check does not validate batch allocation or monetary value. Investigate differences before correcting stock.

Revoke Stock movements and refresh both documents. The check and link should disappear. Existing purchasing permissions still govern access to each document and its posting actions. Switch branches and confirm that previous location filters cannot widen the result set.
