# Position permissions for activated personnel

Run `python manage.py migrate` before serving requests. Migration organization.0006 adds an empty policy to each job position. It does not publish recommendations or activate stored individual grants.

1. As owner, open Organization → Job Positions → Position permissions. Review all personnel and their assigned branches before saving **Active position permissions**. The first save replaces legacy branch defaults for everyone in this position. An empty selection turns off all position defaults. Legacy recommendations are collapsed under the editor and do not publish permissions.
2. Under Personnel, open the employee's permissions. Review every Allow before saving. Saving binds editable Allow choices to the current position assignment and primary branch. Review and save again after reassignment. Deny applies across assigned branches. Inherit uses the position defaults.
3. Check **Effective permissions** per branch. Plan coverage and branch setup still apply. After an ownership transfer the new owner must review and publish again.

## Covered modules and actions

The editor lists the business plan's modules. It marks suspended modules and missing dependencies. Old selections outside the plan remain visible for removal. Each connected action requires an exact deployed contract and a scoped handler. Adding a module to a plan alone grants no position access.

| Module | Actions available to activated personnel |
| --- | --- |
| Dashboard | View on primary branch |
| POS Terminal | Walk-in checkout and own receipts, manual discounts, hold, resume own walk-in sales. All require the primary branch. Grant resume alongside hold for operators who finish their own transactions. |
| Catalog | View branch products, view unit costs |
| Inventory | View stock, adjust existing branch products, transfer within the branch, start a count for manager review. Incoming tracked batches require the inventory manager workflow. |
| Suppliers | Names on orders placed by this branch |
| Purchases | Review branch orders, submit drafts, approve pending orders |
| Customers | Names linked to sales at this branch |
| Sales | View transactions |
| Promotions | View promotions explicitly assigned to the branch |
| Expenses | View, add, edit own entries |
| Reports | View daily sales before returns, export those totals as CSV |

Select the parent view together with each dependent action. The editor shows the dependency under the checkbox. A missing prerequisite disables the dependent action at runtime. Dashboard and POS use the primary branch. Other tools use the selected assigned branch. Position permissions never add global Django group privileges.

Organization, Business Users, Settings and Audit logs remain administrative. Help and messaging keep their existing platform and membership rules. Returns, discarding held sales, receiving goods and applying physical counts have no position controls in this release.

## Acceptance check

Use two activated personnel with the same custom position. Enable products for the position and verify both have access. Deny products for one and check that a direct request is also blocked. Restore Inherit. Allow POS for just one employee and check that discounts remain unavailable until granted. Verify the displayed position on the profile and navigation. Check another assigned branch for read access and confirm an unassigned branch is denied.

To withdraw a grant, remove its position default and review individual exceptions. To block one employee immediately, use Deny. Rolling back the application can restore legacy authorization behavior. Review existing approvals before doing so and retain the policy column to preserve saved choices.


## Follow-up

After permission acceptance, add delete and forward actions to chat. Verify business boundaries and attachment access when forwarding.
