# Secure business workspace and login verification

Approved direction, 2026-12-23. Implement incrementally before Catalog PBAC.
Dashboard pilot remains unchanged until replacement paths are reviewed.

## Workspace contract
Business is the primary tenant context; branch is secondary and optional only
for explicitly business-wide or setup routes. Platform sessions remain separate.
After authentication, select an authorized business (automatic for one,
explicit selection for multiple), then an eligible branch or setup destination.
Never render tenant records before context validation. Navbar identifies both
business and branch; switch business via modal and branch within current business.
Validate membership, lifecycle, branch assignment, subscription and PBAC on
each protected request. Switching is CSRF-protected POST; reject arbitrary IDs,
clear stale workspace state and re-resolve permissions, notifications and landing.
Protect active POS transactions and unsaved forms. Review multi-tab behavior:
session-wide switches must not cause stale forms to mutate another tenant.
Do not relax the existing single-personnel-membership guard until all affected
queries and identity invariants are reviewed.

## Authentication policy
Required / Optional / Disabled. Proposed defaults: platform administrators,
business owners and business administrators Required; personnel Optional.
Platform minimum cannot be weakened by tenant or personal settings.
Use strongest applicable policy for privileged identities; re-evaluate on
workspace entry and privilege changes. Optional personal enrollment requires
verified email. Initial rollout must preserve access until verified email,
delivery and secure recovery readiness are confirmed; do not silently bypass
mandatory challenges. Platform recovery must be designed and tested first.

## Email verification
Password validation precedes a restricted pre-authentication challenge, not a
fully authenticated session. Six-digit cryptographically random code, keyed
digest with separate secret, five-minute expiry, five attempts, 60-second
resend cooldown. Bind to account, purpose and pending session; atomically
consume once, invalidate old codes on resend, enforce aggregate account/IP
limits across challenges. Never log codes. Rotate session on completion.
Reject protected views and APIs during pending authentication. Revalidate
account and policy before completion. Delivery failure fails closed; provide
audited recovery. Protect email and security policy changes with reauthentication.
Email verification is not phishing-resistant; plan TOTP and passkeys later.

## Delivery sequence
1. Inventory authentication, session, tenant and branch consumers; establish
   migration compatibility and threat model.
2. Add workspace resolver and selection in shadow mode with cross-tenant tests.
3. Add policy and challenge persistence, recovery and delivery readiness.
4. Integrate login verification, selection and switching; keep rollout opt-in
   until acceptance and recovery checks pass.
5. Verify sidebar, backend, login destinations, revocation, stale forms,
   multiple tabs, POS locks, email failures, replay, expiry and rate limits.
6. Local UI acceptance and explicit rollout; then resume Catalog PBAC.

No production policy activation, automatic grant conversion or database reset
is authorized by this design document.
