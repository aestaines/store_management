# ENH-322 — Administrator-assisted activation design

Implementation pending. Preserve the accepted email workflow.

Use a server-generated high-entropy temporary credential, shown once to an authorized administrator for private delivery. Store only a Django password hash, with an explicit expiry and mandatory password-change state. Proposed default expiry: 24 hours, subject to owner confirmation. Never email or log the temporary password, place it in URLs, or persist it in session/messages. No operational access before or after password change until tenant isolation is verified.

Issue only after locked staff readiness and permission checks. Invalidate any outstanding email invitation atomically. Restrict first-login requests to password change and logout; deny expired credentials at authentication and request boundaries. Password reset must not bypass the mandatory-change gate. Revalidate scope and expiry during password change under locks; rotate session and revoke other sessions. Audit issuance, cancellation, expiry/reissue and completion without secrets. Define recovery for expired credentials and revoked issuer authority before exposing the UI.

Test unauthorized issuance, readiness failures, expiry, replay, concurrent issuance/change, direct URLs, password reset, session revocation, audit rollback and existing email activation. No UI exposure until these gates are implemented.
