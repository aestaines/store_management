# Online order fulfillment and Delivery Management

Development setup (existing commerce pilot settings and MySQL/MariaDB):

    python manage.py migrate
    python manage.py sync_module_registry --menus --apply
    python manage.py sync_page_registry --apply
    python manage.py sync_operational_capabilities --apply
    python manage.py prepare_commerce --apply
    python manage.py prepare_delivery --apply

Delivery Management (aes.commerce.delivery) requires E-commerce & Online Ordering. Publish a new plan revision containing the delivery module and assign it to the business; existing plan revisions are not changed or automatically upgraded. The preparation queue belongs to the existing Commerce module. Assign page + view/prepare to kitchen or packing staff; assign Delivery Management page + view/manage to dispatch managers, and page + view/deliver to drivers. Drivers must be active, authorized for the selected branch. The owner may act as driver for testing.

1. Confirm the online order: stock reservation becomes permanent and the order enters the preparation queue.
2. Kitchen or packing staff starts preparation and marks prepared. This does not create a POS sale or collect payment.
3. Pickup: mark ready, then confirm pickup. Delivery: assign driver and dispatch via Delivery Management; the assigned driver or authorized manager confirms delivery. Businesses without the add-on can manually dispatch and confirm delivery from order details.
4. COD: confirm delivery, then the owner records exact actual receipt/remittance. Pickup cash/card: record actual receipt at handover. Digital transfer still requires independently verified proof before release. Approved credit requires posting its receivable before release.
5. Post in the authorized POS terminal to reconcile the stock reservation and sale. Prepared online café orders do not generate a duplicate POS kitchen ticket. Complete only after physical handover and financial posting.
6. Customer status notifications include preparation, ready/dispatch, handover, payment and completion. Orders delivered unpaid remain open and due; no automatic cash movement occurs. Driver cash remittance is not a separate driver-ledger feature in this release.

Migration queues confirmed, unposted regular orders; historical ready/dispatched or posted orders retain their existing status for compatibility. Historical fulfillment/payment entries are not silently rewritten. Review already recorded inaccurate payments manually; refund/reversal of posted sales is outside this change.
