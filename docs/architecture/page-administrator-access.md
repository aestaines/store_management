# Business administrator page access

Business Administrator is a tenant membership role, not a job position and not a global Django permission group. Membership alone must not grant operational pages.

## Target contract

- The primary owner configures administrator page grants for an active administrator membership in the same business.
- Store grants against the administrator membership and registered page, with a unique pair and default deny. Do not reuse personnel overrides or create a second personnel identity.
- Require current active account, business, administrator membership, trusted active page, module entitlement, readiness and applicable branch scope on every request.
- Keep ownership transfer, administrator appointment/removal, administrator access configuration, position permission configuration and personnel exceptions owner-controlled until a separate delegation policy is reviewed.
- A page that can indirectly change identity or permissions must be split or retain its existing stronger checks before activation. In particular review personnel lifecycle, invitations, appointments and business users.
- Do not translate existing action-level delegated permissions automatically into full page grants: this can expand privileges. Produce a reviewable migration preview.
- Revoking administrator membership must revoke or invalidate grants; reappointment must not silently restore previous authority.
- Audit changes and reject stale edits. No global permission fallback.

## Rollout

The shadow resolver currently denies administrator access. Keep this behavior until the explicit grant model, assignment service, lifecycle reconciliation and tests are implemented. Existing live authorization remains unchanged.

Before introducing new live enforcement, run CI on the additive registry and personnel foundation. No page is activated by registry synchronization.
