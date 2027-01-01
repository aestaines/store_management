# Store Management invoice series review

Enable the business workspace and sales read flags. Apply the stores approval preparer migration, sync_page_registry, sync_operational_capabilities and prepare_store_sales in that order. Review each preview before using --apply. Existing approval records are preserved. No staff grants are assigned.

Open Store Management → Invoice Management → Regulatory approvals. The primary owner can also use Settings. The selected branch, active Sales subscription and reviewed page and action definitions control workspace access. An owner needs no account-wide invoice or regulatory permission in this workspace. Legacy permission grants are unchanged.

Assign Regulatory approvals under Sales through position permissions or personnel overrides. Always grant View and only the actions needed.

| Grant | Scope |
| --- | --- |
| View | Branch and terminal approvals, including evidence references |
| Prepare | Submit records and edit own pending submissions |
| Verify or Reject | Decide another person's submission. Rejection requires a reason. |
| Draft invoice series | Prepare a branch or terminal range against an active verified approval |

Only the primary owner can handle taxpayer-wide approvals, activate or deactivate evidence, revoke it and change live invoice ranges. Verification is an internal record of an evidence check. It does not obtain external authorization. Staff cannot review their own submissions or historical submissions without a recorded preparer. For an owner-operated business, the owner can verify a personal or historical submission by recording the evidence check in review notes. Activation remains separate. Revocation or deactivation suspends linked active ranges. Replace incorrect verified records instead of editing them in place.

For a read-only check, run `python manage.py check_invoice_access USERNAME BUSINESS_CODE` with the login username and one or more business codes. Run `python manage.py prepare_store_sales` to preview missing sales definitions. Review any changes before applying them. Do not turn on POS allocation to troubleshoot a missing link.

1. Select a branch and open Store Management → Invoice series. Save a draft against a verified approval.
2. Open View. Check the range, dates, reference and terminal list. Taxpayer changes affect every branch, although the preview lists only the current branch's active terminals.
3. Activate the draft using the confirmation dialog. Verify that the next number and remaining count are unchanged.
4. In a test business, check that suspension and closure require reasons. Closure is permanent. Suspended series can only be closed here.
5. Test another branch and an old tab. A branch-specific series must stay confined to its branch. Refresh the review after any change to the series or approval.

The existing lifecycle service validates activation and records the changes. Status changes alone never issue numbers.

## POS allocation pilot

Apply sales migration 0011 before starting the updated application. Keep ERP_INVOICE_BUSINESS_IDS empty for ordinary receipt-only checkout. For local testing, set it to the comma-separated numeric IDs of the test businesses and restart every application worker. Do not use a real authorized range for tests.

Configure the document type as `sales_invoice`. Use distinct prefixes when branch or terminal ranges reuse sequence numbers. The full printed invoice number must be unique within its business. The existing receipt reference remains separate.

Checkout uses the most specific established scope, first terminal, then branch, then taxpayer. Drafts have no effect. A suspended, closed or exhausted assignment continues to block fallback. Activate a replacement at that scope. Multiple active ranges at that scope, invalid approval, expired dates or a previously issued number stop checkout. No range is reset automatically.

Test with two numbers. Charge a sale, reprint it and verify that the next number advanced once. Sell again and confirm Exhausted. A third sale must leave stock and payments unchanged. A second business outside the pilot should still produce its ordinary receipt.

The stored allocation captures the number, series, business, sale and issue time. It does not archive a complete invoice document or certify regulatory compliance.
