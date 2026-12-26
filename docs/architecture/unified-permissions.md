# Unified permissions

Enable ERP_UNIFIED_PERMISSIONS_ENABLED=true in the local Django environment and restart. No schema change or initial grant is required. Turn it off and restart to restore the separate screens. Saved decisions remain in the same tables.

## Owner workflow

1. Choose the business. Open Organization Management, Job positions, Position permissions. The previous action and page URLs both open this editor.
2. Select an application module or search all modules. Expand Products, use View only and add specific actions. Cost editing requires cost visibility. Applying a stock count requires permission to save quantities.
3. Start with an optional template or copy standard actions from another active position in this business. These operations are additive. Sensitive grants need individual selection. Stock adjustments have no separate read permission, so enabling that page includes adjusting stock.
4. Preview the proposed configuration, then review the changes. Confirm to save all changes together. If another owner session changed the data, reload and review again.
5. Open the individual permissions editor for an employee to choose Inherit, Allow or Deny. Removing a position page preserves employee exceptions. Review the listed exceptions and verify the account in its assigned branch.

An explicit page removal clears the position's mapped actions, including previously stored inactive grants. Re-enabling a page starts with its basic view where available. Removing a personal page clears personal allows and retains denials. A suspended subscription does not delete stored decisions. Preview shows configuration only. Live access also depends on the employee, branch, subscription, runtime flags and record scope.

## Acceptance

- Grant Products and Edit to a test position. Confirm the employee sees Edit. Remove Products, review both removals, save, then re-enable Products. Verify editing remains off.
- Deny a single action for an employee and check that a colleague with the same position is unaffected. Check the exception warning when editing position defaults.
- Confirm owner-only pages, unsubscribed modules and unconnected actions cannot be selected. Verify the latest audit entries after a save.
- Verify a second tab cannot overwrite a newer save. Check the layout in light and dark modes on desktop and mobile.

## Adding applications

Register application modules, page routes, action contracts and bindings. Add reviewed runtime coverage to reviewed_actions and explicit dependencies to DEPENDENCIES when required. The editor groups retail modules under Store Management. New features remain unavailable until reviewed. Runtime authorization stays in each protected endpoint.
