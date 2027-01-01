# Using multiple self-order kiosks

## Before service

1. Apply migrations with `python manage.py migrate` before opening terminals. Reload all kiosk and POS tabs together. Clear and reload any unpaid kiosk carts from the previous version.
2. Use a separate signed-out browser session on each customer device. Open `/sales/kiosk/` on the same ERP server reachable by the cashier. Each device displays a pairing code valid for five minutes.
3. On one authorized cashier POS in the target branch, open the tablet icon, enter the device code, expand **Pair a kiosk** and press **Pair device**. Repeat once per kiosk. Pairing lasts 12 hours. Five kiosks and three tills require five pairings per session. Use separate cashier sessions for different tills.
4. Under **Kiosk Management**, give each device a distinct name, configure its display and printer, and check its status. Pairing depends on the original operator retaining access. All tills use the branch's default sales location.

## Serving a customer

The customer submits a featured order and gets an eight-digit number and QR code on screen and on any printed order slip. This is an unpaid order. The QR contains only the number.

Open the tablet icon at any authorized till with an empty cart. Use one of these options.

- Focus the code field and scan using a QR-capable keyboard scanner configured to send Enter.
- Select **Scan with camera** when available. The browser must support QR detection and camera access. Use HTTPS for network devices.
- Type the number and press **Load order**, or tap **Load** next to the matching order.

The badge counts all unpaid kiosk orders including claimed ones. The visible POS polls every ten seconds. Check the number and items with the customer before collecting payment. The queue shows estimated totals. Final pricing and ingredient availability are checked at checkout.

## Claims and timing

- Loading reserves checkout for one terminal session. Other tills see the POS code. A stale queue cannot override the server lock.
- Before collecting payment, tap **−** to reduce an item by one or **×** to remove a line. Confirm the change with the customer. This saves the correction under the same reference, recalculates the estimate and releases surplus reserved ingredients. The original paper slip may show a different estimate. Additional products and increases require a separate order.
- **Park order** releases the claim and keeps the unpaid order in the kiosk queue. The pause control on the last line also parks it. Use this to serve a priority customer, then load the original number again. Reapply any customer details, discounts and payment entries when resuming. To recover a closed dialog or refreshed tab on the same terminal session, use **Resume**. Reloading replaces the previous claim.
- Claims expire two minutes after the last successful renewal. A visible, active till renews every 30 seconds while there has been interaction in the last 90 seconds. If the till disconnects, wait for expiry. Verify any uncertain payment in Transactions before retrying.
- The existing 15-minute ingredient reservation and two-hour unpaid order lifetime run separately. Loading an order does not extend either.
- Completed orders disappear on refresh. Paid made-to-order items follow the kitchen queue. Use the pickup number issued at checkout.

## Cancelling an unpaid order

Use **Park order** to serve another customer first. Use **Cancel order** only when the entire unpaid request should be permanently closed.

1. Load the customer's order and confirm the number. If you already collected payment, verify the transaction before continuing. Cancellation does not refund money.
2. In Checkout, select **Cancel order** by the order number. This requires POS checkout access and the Held sales discard permission. Only the terminal holding the active claim can cancel.
3. Enter a reason and choose **Confirm cancellation**. Choose **Keep order** to go back without changes.

Cancellation removes that reference from the unpaid queue, releases its reservations and records the cashier, timestamp and reason. It creates no sale or kitchen ticket. The previous slip and QR code cannot reopen the order. Refresh the POS after applying the migration.
