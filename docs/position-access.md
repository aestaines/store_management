# Position permissions for activated personnel

Run `python manage.py migrate` before serving requests. Migration organization.0006 adds an empty policy to each job position. It does not publish recommendations or activate stored individual grants.

1. As owner, open the position's role planner. Review all personnel and their assigned branches before saving **Active position permissions**. The first save replaces legacy branch defaults for everyone in this position. An empty selection turns off all position defaults. Recommendations remain separate.
2. Under Personnel, open the employee's permissions. Review every Allow before saving. Saving binds editable Allow choices to the current position assignment and primary branch. Review and save again after reassignment. Deny applies across assigned branches. Inherit uses the position defaults.
3. Check **Effective permissions** per branch. Plan coverage and branch setup still apply. After an ownership transfer the new owner must review and publish again.

These controls cover Dashboard, walk-in POS checkout with the operator's own receipts, manual discounts with checkout, and read-only products, stock and sales. Dashboard and POS require the primary branch. Holds, returns and other writes are outside this rollout. Legacy branch approvals alone cannot open POS.

## Acceptance check

Use two activated personnel with the same custom position. Enable products for the position and verify both have access. Deny products for one and check that a direct request is also blocked. Restore Inherit. Allow POS for just one employee and check that discounts remain unavailable until granted. Verify the displayed position on the profile and navigation. Check another assigned branch for read access and confirm an unassigned branch is denied.

To withdraw a grant, remove its position default and review individual exceptions. To block one employee immediately, use Deny. Rolling back the application can restore legacy authorization behavior. Review existing approvals before doing so and retain the policy column to preserve saved choices.
