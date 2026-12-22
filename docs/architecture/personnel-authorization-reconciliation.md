# Personnel authorization reconciliation

## Deployment and acceptance

After merging, pull master, apply migrations, and run Django system checks.
Preview `python manage.py sync_operational_capabilities` and then use
`--apply` to register the eight explicit operational contracts. Registration
does not grant permissions to any position or user.

Run `python manage.py audit_personnel_access` to report conflicts. The
optional reconciliation command requires an active platform actor and explicit
business ID; preview before applying. It only revokes residual delegated
grants on inactive administrator memberships, with audit logging.

## Acceptance checklist

- An active personnel account with inactive administrator history can access its profile.
- Remove inactive administrator membership without deleting personnel identity.
- Existing personnel portrait renders in the navbar.
- Configure a mapped position capability and verify the relevant sidebar link and handler.
- Revoke that explicit grant and verify legacy inheritance cannot restore it.
- Verify individual authorized allows and explicit denials.
- Verify subscription suspension, invalid branch and inactive account deny access.
- Verify unrelated tenant records remain inaccessible.

## Compatibility boundaries

Explicit resource records override corresponding legacy inherited actions.
An action with no explicit record retains legacy behavior. Individual exceptions
remain subject to existing assignment-bound approvals and eligibility.
Only eight mapped actions are integrated; other resources are configuration
only until their handlers are explicitly secured. Existing account-level photos
are not automatically copied into personnel photo records. The audit is
read-only; ambiguous global authority or branch conflicts require review.
Owner operational navigation and catalog tenant isolation are separate work.
