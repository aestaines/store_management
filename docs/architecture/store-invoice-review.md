# Store Management invoice series review

Enable the business workspace and sales read flags. Use a primary owner account with the existing manage_invoice_series permission and access to the sales invoice series page. Staff view grants alone cannot change configuration.

The primary owner can also check Settings → Invoice series for the current operational branch. The list requires active Sales page and action definitions. Management additionally requires the account permission `accounts.manage_invoice_series`. The allocation switch does not grant access.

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
