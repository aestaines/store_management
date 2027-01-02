# Driver cash accountability

## Scope

Delivery Management already supports dispatch and physical handover without payment.
This increment adds order-specific COD custody and auditable partial/full remittance.
It uses existing branch-scoped Delivery Management and Commerce actions, and a
read-only Funds & Treasury tab. No new plan module or page activation is required.

## Flow

1. Seller confirms the order, preparation staff prepares, and dispatch assigns an
   authorized driver. No payment or treasury funding entry is made.
2. Driver confirms physical delivery. If the driver actually receives the full agreed
   product amount, they report it separately with the actual amount and a receipt
   reference. Only the assigned driver can report their collection. The owner can
   explicitly record a verified report on behalf of the assigned driver when needed.
3. The customer sees that driver cash was reported and confirmation is pending;
   they must not pay again merely because business remittance is pending.
4. Owner physically receives cash from the driver. Record each counted remittance
   (including partial amounts) and its receipt reference. Outstanding balances
   remain attributed to the driver. Duplicate receipt references, repeated keys,
   negative amounts, and amounts greater than the outstanding balance are rejected.
   Only when the full amount is remitted is the order arrangement marked collected.
5. Post the order exactly once through the existing POS checkout, putting the full
   received cash in the selected drawer. Until full remittance and posting, keep received cash in a controlled handover envelope separate from the POS drawer. Use the ordinary verified POS collection
   or matched deposit import to transfer the cash to Treasury. **Do not also record
   driver remittance as external funding.**

Funds & Treasury > Driver cash lists order-level custody and receipts, plus per-currency
totals of unremitted cash and received cash awaiting POS. These are not included in
spendable fund balances. Historical custody remains visible to users with authorized
Treasury view access for the branch even if Delivery Management is later removed.
Existing paid COD orders are not retroactively changed or backfilled.

## Deliberate limits

- Whole-order customer payment only; partial driver *remittances* supported.
- No automatic write-off or employee payroll deduction for a shortage.
- No deposit directly into a Treasury account; POS drawer posting and verified collection
  remain the existing financial path, avoiding duplicate cash entries.
- No reconciliation of historical payments, refunds, reversals, or disputed customer
  collection reports in this increment. Resolve discrepancies through authorized review
  before posting.
- No new role or global grant. Driver records only their assigned delivery; primary
  owner verifies custody/remittance using existing Commerce access.

## Acceptance checks

- Attempt premature, mismatched, unacknowledged or duplicate COD report.
- Confirm actual full customer cash while payment arrangement remains due.
- Receive 80 of 100, verify outstanding 20, no POS sale or Treasury fund entry.
- Replay receipt, over-remit, and attempt a forged cross-driver receipt.
- Receive final 20, verify collected status, exactly one POS sale and stock posting.
- Funds & Treasury custody totals clear after POS posting; no duplicate fund entry.
- Driver cannot settle remittance; no visibility of another branch/customer.
- Non-driver pickup/digital/credit and manual delivery without the optional add-on unchanged.

Migration: `python manage.py migrate`. No registry synchronization is required for this increment.
