# Manual subscription billing

## Rollout

Back up the database, install dependencies with `python -m pip install -r requirements.txt`, run `python manage.py migrate --plan` and apply `python manage.py migrate`. Core 0005 adds optional PHP pricing to plan revisions and creates statement and payment tables. It does not charge, enroll or change the term of any existing business. Reversing the migration after use would discard billing history.

## Platform administrator

1. In Subscriptions → Plans, publish a new revision with the agreed price per cycle and Monthly or Annual. Blank pricing leaves a revision unpriced. Review the price and modules before publishing.
2. In Businesses, load the priced revision for one business. Agree on a finite initial end date and confirm the subscription. Enrolling is separate from payment. An existing open-ended subscription must be given an agreed end date explicitly before renewal billing.
3. In Manage subscription, choose Issue statement. Check the business, plan, amount, term and due date. Supply the actual receiving account and payment instructions. A second attempt opens the outstanding statement instead of creating another. Only one full cycle is billed at a time.
4. In Subscriptions → Billing, filter by Under review. Open the proof and independently match the reference, method and amount to money received. Approve only a verified transfer. Reject mismatches with a reason so the owner can correct them. For funds received directly, use Record a verified payment on an open statement, including a unique transaction or cash receipt reference.
5. An open statement can be cancelled. A pending proof must be resolved first. The plan and end date cannot be replaced while a statement is open or in review. Paid statements remain in the ledger. Refunds, partial payments, prorating and reversal entries are outside this workflow.

### Private payment attachments

When recording a verified payment or approving an owner’s proof, use **Upload files** or take a photo. On desktop, **Use camera** needs HTTPS or localhost and camera permission. Capture or cancel before confirming. On mobile, **Take photo** uses the device picker where supported. If camera access is unavailable, upload a saved file.

Attach up to five files, 5 MB each and 15 MB combined, including the photo. Use JPEG, PNG or WebP images up to 16 megapixels, PDF, Word (DOC or DOCX) or Excel (XLS or XLSX). Use unencrypted Office files without macros. Images are resized and converted to JPEG. Document format checks do not scan for malware. Open only trusted files.

Core 0006 stores this evidence in the database with the payment and uploader. Include it in protected backups and allow for storage growth. Only platform super administrators can download the files from the payment history. Invalid uploads prevent recording and renewal. Owner proof remains separate.

## Business owner

Open My Subscription to see businesses for which you are the active primary owner. The dashboard shows the current revision, modules, price, expiration, a seven-day reminder and statements. Open the statement to print or save a PDF. Transfer funds outside the platform using the displayed instructions. Submit the full amount, payment method, reference and a JPEG, PNG or WebP image up to 5 MB and 16 megapixels. Avoid including unrelated personal details. A submission is pending until the administrator verifies receipt.

## Controls and reporting

- One verified method and reference pair can settle only one statement. Approval and direct recording extend the end date once by a calendar month or year from the later of verification and the previous end. The day is clamped to the last valid day in the target month, using the configured time zone. Pauses and module suspensions remain in force.
- Owners only see records for their current businesses. Platform super administrators can review all subscription statements. Proofs are re-encoded as JPEG and held in the database behind an authenticated view. Include them in protected backup, capacity and retention planning.
- Totals cover matching businesses and plan codes across all statement statuses. Outstanding includes pending proof. Collections are grouped by verification time, not bank settlement time. The statement and cash collection summary are operational records. No tax invoice or accounting journal is generated.
- Payments are manual. No gateway, recurring debit, automatic statement generation, SMS or changes to live staff permissions are included. Expiration notices appear on the owner dashboard.

## Payment notifications

Apply core 0007 before serving requests. Owners see a bell on signed-in pages. Submitting a proof creates a pending acknowledgement for the current authorized primary owner and a review alert for each active platform super administrator. Approval and direct recording send the owner a verified amount and new end date. Rejections direct the owner to the statement to see the reason and resubmit. Cancellation also alerts the owner. A verified term extension leaves any pause or suspension in force.

The bell updates on page load. Opening a notification marks it read. Billing access is checked again when listing notices, opening the statement and sending mail. Notifications start with new events. They do not backfill old payments.

Email uses the existing branded template and Django email backend. Configure SMTP, sender and `BILLING_SITE_URL` (the trusted public HTTPS origin, without a path) for deployment. Without that setting, links use the request origin. Console mode prints email locally. The application attempts delivery once after commit for recipients with an email address. Failures are logged and do not reverse payment. There is no retry worker. Messages exclude files, account instructions and transfer references.
