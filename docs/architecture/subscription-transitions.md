# Subscription transitions

Owner access is scoped to the selected business under My Subscription. The owner can cancel at term end after acknowledging loss of access. Undo is available until expiry. Resolve open statements first. Plans without an end date require a platform administrator to establish a term.

A public offer that removes any module or lowers the annualized price needs approval for renewal. Monthly prices are multiplied by twelve for comparison. Upgrades with an additional charge normally require an upgrade statement and verified payment. Same-price revisions can be approved without a charge; other immediate approvals require explicit confirmation of a separate payment arrangement or waiver. No automatic charges, credits or refunds are created.

Pending, payment-awaiting, and scheduled requests block new renewal statements and manual plan/end-date changes. Resolve existing statements before a new request; a stale request must be declined or withdrawn and resubmitted. Exceptional manual changes to priced plans or terms require explicit acknowledgement, a reason and confirmation. Existing access expires at the saved boundary through normal entitlement checks. A scheduled change never grants an additional paid period.

## Operator setup

Run the following in the same environment as Django. The first invocation previews due request IDs. The second applies eligible changes one at a time.

~~~powershell
python manage.py process_subscription_changes
python manage.py process_subscription_changes --apply
~~~

Schedule the second command every five minutes in the deployment scheduler. For Windows Task Scheduler use the project virtual environment's python.exe, arguments manage.py process_subscription_changes --apply and the repository root as Start in. Monitor exit codes. A delayed worker leaves expired access unavailable.

After a downgrade is applied, issue a statement at the new rate and verify the full renewal payment. Cancellation deactivates the subscription and keeps business records. Return to subscription management to arrange later reactivation.

A changed owner, disabled target, conflicting statement or inconsistent terms can block processing. Inspect Plan changes → Scheduled. Resolve the condition and retry or close a blocked request with a reason. Closing leaves the term expired and requires manual reconciliation. Repeated runs skip completed changes.

## Immediate termination and new terms

Platform administrators can terminate a subscription from Manage subscription. Use Pause for temporary restrictions. Resolve open statements and payments under review before termination. Enter a reason suitable for the owner and acknowledge the immediate loss of access. Review the business, plan and affected requests before confirming.

Confirmation closes pending and scheduled requests as superseded. The closed subscription keeps its former dates, billing history, module suspensions and business records. The audit entry records when access ended. No refund is issued.

After termination or completed cancellation, the administrator can choose an active plan revision and supply a future end date. Verify payment arrangements separately. Review and confirm reactivation to start a new term immediately. Existing suspensions must be retained during reactivation and can be reviewed separately afterward.

## Upgrade payment statements

For a higher price on the same billing cycle with no coverage reduction, select Preview prorated charge under Plan changes. Check the business, dates, current price and proposed price. Provide payment instructions and a due date before expiry, review the amount and issue the statement. The default is verification before activation; the exceptional direct approval path requires affirmative acknowledgement and an audited explanation.

The quote uses local calendar days including the preview date and excluding the end date. Multiply the positive price difference by remaining days divided by total days and round once to centavos, half up. The approved statement amount stays fixed until voided. An explicit initial term must match one cycle. For a renewal the period begins at the later of the prior expiry and verified payment time. Custom terms, overlapping prepaid periods and cycle changes need manual review. Where the current term has a future fixed end date, enter a positive agreed upgrade charge and pricing explanation on a reviewed manual upgrade statement. The quoted amount remains fixed and payment verification still switches the plan without extending the term. Equal-price, same-cycle revisions can be approved without another charge.

The owner can submit proof through My Subscription. Full verification before expiry changes the plan without extending the end date. An open upgrade statement blocks another request or renewal. Reject invalid proof before voiding an open statement. A void closes the request and leaves coverage unchanged. Reconcile any transferred funds separately. No automatic debits, refunds or credits are issued.


## Subscription Operations Center and first enrollment

Open Subscriptions (Operations tab) for pending plan requests, payments to verify,
unpaid statements, scheduled changes, active, expiring, expired and closed
subscriptions. The Businesses tab is administrative term management, not the
upgrade request queue. Every owner request remains visible in Plan changes,
including decision history, and notifies active platform administrators.

To enroll a new paying business, assign an active primary owner, load a priced
plan in Businesses → Enroll, then select Issue initial-payment statement.
Confirm payment instructions and due date. The subscription is created inactive
with no expiration until the full first payment is verified. Verification
starts the first term and activates it exactly once. A cancelled initial
statement leaves enrollment inactive; reissue a new statement or terminate
the inactive enrollment. Manual enrollment of priced plans requires explicit
confirmation of a separate payment arrangement or waiver. Unpriced administrative
enrollment and existing manual reactivation remain separate.

The owner sees the first payment statement and progress in My Subscription;
upgrade requests show request, review, payment, verification and activation
steps. Renewal does not approve an owner upgrade.
Administrator-only duplicate warnings link to the already verified statement
without exposing another tenant's payment details to the owner. Reject invalid
proof before cancelling a statement; never delete the original verified record.

Deployment requires the additive core migration 0027_initial_subscription_payment.
Existing subscriptions and statements remain unchanged (both added flags default
to false). Payment remains manual/external; there is no payment gateway. Schedule
the term-boundary command in production; it is not automatically scheduled by
this change.
