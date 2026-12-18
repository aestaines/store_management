# ENH-322 — Personnel invitation acceptance

## Scope

Controlled local testing only. Newly activated personnel can manage their own profile, password and sessions. Operational modules remain blocked pending tenant isolation. Administrator-assisted activation, batch registration and full lifecycle management are not included.

## Local acceptance checklist

After the approved PR is merged, pull master, back up the database, run migrations and restart Django. Configure SMTP in the local environment without committing credentials. Use a test mailbox and pending personnel identity.

1. Sign in as the business owner. Open Personnel and select a pending employee.
2. Assign an eligible active branch and primary branch. Open the envelope action and inspect readiness.
3. Send invitation. Confirm the email contains the acceptance URL and private code. Confirm Invited status and filter.
4. Try immediate resend; it must be blocked. Cancel and try immediate send; it must also be blocked. Wait at least 60 seconds before sending again.
5. In a private browser, open the invitation link. Try a mismatched password, then a strong matching password. Do not share the code or password in screenshots.
6. Confirm redirect to login, sign in, and verify profile access. Verify direct POS and catalog URLs return 403. Confirm logout works.
7. Confirm the owner sees Active status and the used invitation cannot be reused.
8. With a separate test identity, submit five invalid acceptance requests within 15 minutes; the sixth must return 429. Wait for the window to expire. Shared IPs share this limit.
9. Record unexpected results with secrets redacted. Do not enable real staff operational access.

## Known limitations

The acceptance limiter uses connection IP and fixed windows. Trusted proxy configuration, expired throttle row cleanup and broader email abuse prevention need production review. Email delivery is external and cannot be rolled back by the database. Existing legacy active personnel are not automatically restricted. This checklist is not a production security certification.

## Manual acceptance record — 2026-12-18

Project owner reported all 11 checklist items passed: personnel listing, pending personnel, role and branch, invitation, email verification, Invited status, password setup, personnel login, access restriction, Active status and invitation security. Master CI run 50262169900 passed. Separate manual expiry, cooldown and throttle checks were not reported. Controlled testing only.
