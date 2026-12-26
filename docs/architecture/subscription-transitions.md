# Subscription transitions

Owner access is scoped to the selected business under My Subscription. The owner can cancel at term end after acknowledging loss of access. Undo is available until expiry. Resolve open statements first. Plans without an end date require a platform administrator to establish a term.

A public offer that removes any module or lowers the annualized price needs approval for renewal. Monthly prices are multiplied by twelve for comparison. Other accepted changes retain the existing immediate approval workflow. No automatic charges, credits or refunds are created.

Scheduled requests block renewal statements and manual changes to the plan or term. Existing access expires at the saved boundary through normal entitlement checks. A scheduled change never grants an additional paid period.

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

## Optional prorated upgrade statements

For a higher price on the same billing cycle with no coverage reduction, select Preview prorated charge under Plan changes. Check the business, dates, current price and proposed price. Provide payment instructions and a due date before expiry, review the amount and issue the statement. The existing direct approval path remains for payment arrangements handled separately.

The quote uses local calendar days including the preview date and excluding the end date. Multiply the positive price difference by remaining days divided by total days and round once to centavos, half up. The approved statement amount stays fixed until voided. An explicit initial term must match one cycle. For a renewal the period begins at the later of the prior expiry and verified payment time. Custom terms, overlapping prepaid periods, zero charges and cycle changes need manual review.

The owner can submit proof through My Subscription. Full verification before expiry changes the plan without extending the end date. An open upgrade statement blocks another request or renewal. Reject invalid proof before voiding an open statement. A void closes the request and leaves coverage unchanged. Reconcile any transferred funds separately. No automatic debits, refunds or credits are issued.
