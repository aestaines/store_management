# RBAC-04 · Personnel and branch approvals

![Owner and employee views](branch-permissions.svg)

## Where to make a change

1. Platform Roles & permissions lists seven standard legacy groups. Create missing roles is an explicit superuser action. It preserves customized groups. A saved matching group supplies the personnel template for that role, including an empty group. Without a matching group the shipped defaults apply. Personnel without a matching role start with no inherited permissions.
2. Organization → Job positions → Role planner recommends a business role. Assign the employee to that position and an active branch. A title alone grants nothing.
3. Business Users → Personnel → Permissions shows the saved template, individual decisions and branch roles. The same link appears in Edit personnel. Inherit, Allow and Deny are separate decisions. Save returns to the editor. Allow records a business exception without bypassing branch approval. Deny blocks matching live views.
4. The primary business owner selects the branch, reviews the named employee and actions, confirms and chooses Approve role. Revoke role removes that assignment. A delegated administrator can change only permitted individual settings. The platform administrator cannot approve a business role.
5. Active personnel with a restricted login open My access from the account dropdown and select their branch. Available now contains read-only links to approved product, inventory and sales records. Products require a stock record in the branch. See the separate cashier approval below for Dashboard and POS.

## Review and acceptance

Branches wrap on small screens. The template value, saved decision and resulting configuration appear together. The branch card separates approved roles from currently accessible views. Test empty and partially seeded databases, an empty customized group, saves and reloads, primary and secondary branches, pending staff, changes of position, revoked assignments, plan suspension and direct URLs. Old assignments need explicit approval. The approval records the appointment, role version and owner. A role revision requires fresh approval. Verify light/dark palettes and mobile layout during manual acceptance.

## Account labels

Use **User** for the ordinary business account type. **Personnel** remains the staff directory, employment and onboarding area. Existing database values and old import files retain the Personnel code. Display a job position separately from the account type. The name change has no effect on authorization.

## Employee view · My access

![My access wireframe](my-access-proposal.svg)

The account dropdown places My access below My profile for activated users with a restricted login. The sidebar no longer includes a permissions link. Show the current position, assigned branches and available branch tools. Switching branches here only changes the summary. The empty state directs users to their business administrator. The management screen retains role approvals, overrides and template details. The employee view omits them. No additional permission is required. Each destination checks access independently.

## Cashier access · primary branch

![Cashier approval and employee dashboard](cashier-access.svg)

1. Activate the User with a valid primary branch. A job title alone cannot authorize a sale.
2. In Business Users → Personnel → Permissions, choose the primary branch. Save Allow for Dashboard, POS and any manual discount exception. An approved current position role containing Open POS can also supply POS when set to Inherit. Deny takes precedence.
3. The owner reviews the saved actions and chooses **Apply saved cashier access**. This explicitly approves walk-in checkout. Existing settings acquire no access during migration. Read the per-action status. Dashboard requires its platform module. POS requires a current POS subscription with dependencies, active primary assignment, default sales warehouse and terminal. Discounts require live POS.
4. Refresh the employee page for the updated sidebar or sign in again. Login opens the personal Dashboard first, then POS if only POS is available, otherwise Profile. My access also links to these tools at the primary branch.
5. Use **Revoke cashier access** to withdraw authorization. Review again after changes to the three saved decisions, appointment or primary assignment. Check direct URLs and API calls after revocation.

The dashboard lists only the signed-in cashier’s transactions today. Walk-in checkout uses active products stocked at the default location. Customer directory access and held carts remain unavailable to these staff. Cashiers can reopen their own walk-in receipts only. The platform roles and other operational screens retain their existing authorization.
