# ENH-322 — Administrator-assisted activation design

Controlled local release candidate; CI and manual acceptance required. Preserve the accepted email workflow.

Use a server-generated high-entropy temporary credential, shown once to an authorized administrator for private delivery. Store only a separate Django password hash with explicit expiry; keep login disabled until permanent password setup. Proposed default expiry: 24 hours, subject to owner confirmation. Never email or log the temporary password, place it in URLs, or persist it in session/messages. No operational access before or after password change until tenant isolation is verified.

Issue only after locked staff readiness and permission checks. Invalidate any outstanding email invitation atomically. Require permanent password setup through the signed-out assisted acceptance page before enabling login. Deny expired credentials at setup. Disabled accounts cannot use ordinary password reset. Revalidate scope and expiry under locks; do not create a session at setup. Audit issuance, cancellation, expiry/reissue and completion without secrets. Define recovery for expired credentials and revoked issuer authority before exposing the UI.

Test unauthorized issuance, readiness failures, expiry, replay, concurrent issuance/change, direct URLs, password reset, session revocation, audit rollback and existing email activation. No UI exposure until these gates are implemented.

## Local UI acceptance

As owner, open a ready pending employee's invitation action. Generate a temporary credential, copy privately, and verify it is not displayed again on the management page. In a private browser open the setup link, enter username and credential, test mismatched passwords, then set a permanent password. Sign in with the permanent password; confirm restricted profile access and denied operational access. Verify the old credential fails. With another pending employee, cancel and regenerate; verify the old credential fails and email issuance is blocked until cancellation. Never include credentials in screenshots. Expiry is 24 hours; acceptance attempts share the email acceptance IP limiter. Production proxy and abuse prevention remain outstanding.

## Manual acceptance record — 2026-12-18

Project owner reported 19/19 checks passed (administrator interface 5/5, employee activation 7/7, security and recovery 7/7). Master CI 50282228442 passed. Observation: My Profile has no photo. Profile photo integration is a follow-up. Controlled local acceptance only; no production approval.


## Account lifecycle and profile acceptance (PR 71)

Automated CI succeeded for ee20864 (run 50291760185). Manual acceptance remains pending.

After merge, back up the local database, pull master, run migrate and check, and start the local server. Verify:
- Owner and personnel: upload, replace, remove a profile photo; navbar follows the change; invalid images preserve the previous photo.
- Directory, administrator business index, administrator membership list and personnel: page sizes 10/25/50/100, counts, navigation, search and filter retention.
- Owner: deactivate a restricted active personnel account; old sessions and password stop working, branch assignments are revoked.
- Reopen inactive personnel: Pending, no usable login; assign branch and primary branch, then complete fresh email or assisted activation.
- Active account: emailed password reset works and revokes tracked sessions; a link issued before deactivation cannot restore access.
- Verify cross-business access remains denied and newly activated personnel still cannot access operational modules.

Account portraits without personnel memberships are stored separately; multiple active personnel memberships do not expose an ambiguous portrait. Migration accounts.0019 is required. This is controlled local acceptance, not production approval. Password reset request throttling, comprehensive concurrency testing, permission overrides and operational tenant enforcement remain outstanding.

Manual acceptance on Dec 18, 2026: Chief Alex reported 28/28 passed across profile, pagination, lifecycle and recovery. Requested refinement: use confirmation modals for simple status changes and retain applied filters and pagination. Production approval remains separate.
