# Branch access comparison

Run on a protected database copy with a known personnel account. Replace the sample IDs with a business, branch and user ID. The operator is the user ID, not the staff membership ID.

```shell
python manage.py compare_branch_access --business 12 --branch 32 --operator 57
python manage.py compare_branch_access --business 12 --branch 32 --operator 57 --action aes.retail.inventory.view
```

The command reads current records. It never changes permissions or writes comparison results to the database. It covers the six reviewed personnel actions in the cashier, stock viewer and sales viewer templates. Owners and administrators acting in their administrative capacity are outside this comparison.

- **legacy_candidate** combines the manifest's Django permission reference, the legacy store filter and the restricted login rule. An unrestricted filter matches every branch. Individual views can have additional checks or use different selectors.
- **proposed** requires an eligible staff identity, tenant and branch scope, module readiness and a reviewed role after overrides. Restricted personnel can have a positive proposal while live middleware continues to block operational pages.
- **differs** flags candidates for manual review. For a proposed loss check the reason, setup requirements, assignment and plan. For a proposed gain verify the role and object boundaries before enabling the route. Even matching results require endpoint tests.

Repeat for a second assigned branch and an unrelated business. Confirm that the unrelated business yields a negative proposal. Check suspended dependencies and expired terms. POS also needs a primary assignment, default warehouse and terminal. The comparison cannot validate an actual lease, record ownership, in-flight checkout or transaction state. Never use it as a request guard.

## Legacy helper inventory at 66442b5

Direct calls outside the helper, excluding comments, counted from the Python syntax tree.

| Area | Calls | Review focus |
| --- | ---: | --- |
| Customers and suppliers | 2 | Related transaction history and separate parent lookup |
| Dashboard | 1 | Aggregates when the primary store is absent |
| Expenses | 5 | List, edit, delete, attachment and branch choices |
| Inventory | 1 | Warehouse selector and callers |
| Promotions | 5 | Global versus branch rules in views and forms |
| Purchases | 5 | Warehouse ownership on orders, receipts and returns |
| Reports | 7 | Sales, stock, purchases, expenses and expiry reports |
| Sales | 5 | Sales lookup and return workflows |

An unrestricted queryset at a helper is a review signal. Trace each caller's other filters, route permissions and object checks before drawing conclusions about exposed data.
