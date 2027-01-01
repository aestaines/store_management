"""Built-in guides. Only the shared guide is unconditional."""
from .help_registry import chapter
from .store_guide import STORE_CYCLE


REFERENCE = [
    {"id": "getting-started", "title": "Getting started", "description": "Sign in and find the right business.", "faqs": [
        {"question": "How do I choose the right workspace?", "answer": "Open All Applications and check the business in the top bar. Select an assigned branch when the application requires one. If the business is missing, ask your administrator to check the invitation and membership."},
        {"question": "Why do I see different menu items from another user?", "answer": "Menu items are shown according to your assigned role and permissions. Contact your business owner or administrator if you need access to a task that is part of your job."},
    ]},
    {"id": "organization", "title": "Organization management", "description": "Configure official positions, organizational units and reporting relationships.", "faqs": [
        {"question": "How do I set up the organization?", "answer": "Authorized personnel managers open Organization Management, select the business, create unit types, units and job positions, then use Personnel Assignments to appoint personnel."},
        {"question": "Does an official job position grant system permissions?", "answer": "Access depends on the permissions assigned to the position, individual overrides and branch access. A job title alone does not guarantee access."},
        {"question": "Can personnel have more than one official position or supervisor?", "answer": "A personnel membership may have one current official position and multiple current supervisors, with at most one primary supervisor. Additional duties do not require another official position."},
        {"question": "What happens during promotion or transfer?", "answer": "Saving a different position or unit ends the previous appointment and creates a new current appointment. History remains available and system roles do not change."},
        {"question": "What happens to appointments when personnel are deactivated?", "answer": "Current appointments and incoming and outgoing reporting relationships end. History is retained. Reopening and activating personnel does not automatically restore those links."},
        {"question": "Why can I not deactivate an organization record?", "answer": "Current appointments, active child units or active units using a type may prevent deactivation. Resolve those dependencies first. Historical records are retained."},
    ]},
    {"id": "appearance", "title": "Personal appearance", "description": "Customize your own workspace.", "faqs": [
        {"question": "How do I change my theme?", "answer": "Open My profile, then Appearance. Choose a color palette and Light, Dark or System mode. Preview the changes and select Save preferences. Your choices are saved to your account and do not change other users' settings."},
        {"question": "How do I quickly switch between light and dark mode?", "answer": "Use the sun or moon button near your username. It saves your display mode without reloading the page. To follow your device again, choose System in Appearance and save."},
        {"question": "How do I restore the original theme?", "answer": "Open Appearance and select Restore default to return to AESBizNiz Signature in Light mode."},
    ]},
    {"id": "store-settings", "title": "Store settings and VAT", "description": "Understand how store tax and payment settings affect daily operations.", "faqs": [
        {"question": "What happens when Product prices include VAT is enabled?", "answer": "When enabled, the selling price of a VATable product is treated as already including VAT. The POS extracts the VAT portion from that price; it does not add VAT on top. For example, a VAT-inclusive price of ₱112 at 12% contains ₱100 VATable sales and ₱12 VAT."},
        {"question": "What happens when Product prices include VAT is disabled?", "answer": "When disabled, the selling price of a VATable product is treated as before VAT. The applicable VAT is added during checkout. For example, ₱112 plus 12% VAT results in ₱125.44."},
        {"question": "Does changing the VAT-inclusive setting change product prices?", "answer": "No. The setting changes how prices are interpreted for future sales; it does not automatically edit catalog selling prices. Completed sales retain the tax-pricing mode recorded when the sale was created."},
        {"question": "Does the VAT rate change a product from VAT-exempt or zero-rated to VATable?", "answer": "No. The product's tax classification determines whether it is VATable, zero-rated, or exempt. The store VAT rate applies to VATable products only."},
    ]},
    {"id": "regulatory-approvals", "title": "Regulatory approvals and invoice series", "description": "Understand approval verification, expiry indicators, and invoice-series status.", "faqs": [
        {"question": "What do the colors in the Regulatory Approval expiry column mean?", "answer": "Green means more than 30 days remain before the recorded expiry date. Yellow means 1 to 30 days remain. Red means the approval expires today or the expiry date has passed; the number of days overdue is shown. Gray means no expiry date was recorded."},
        {"question": "How is Days to Expiry calculated?", "answer": "The counter is calculated dynamically from the approval's recorded expiry date and the current local date. It is not a manually maintained value. A negative day count means the expiry date has passed."},
        {"question": "Does a Verified approval automatically remain active after its expiry date?", "answer": "Verified records that the supporting authorization was checked; it does not by itself mean the authorization is currently active. Expired approvals are processed by the `process_expired_regulatory_approvals` management command, which deactivates the approval while preserving its Verified status and suspends linked active invoice series. The command must be scheduled to run daily by the deployment environment (for example, Windows Task Scheduler or cron); until that schedule is configured, an administrator must run it manually. The expiry indicator itself is informational and is not a substitute for checking the authorization's validity."},
        {"question": "Does the system apply a grace period after an approval expires?", "answer": "No. The current design does not assume or apply a grace period. Any future grace-period support would require a verified basis for the specific authorization and explicit configuration."},
    ]},
    {"id": "pos-sales", "title": "POS and sales", "description": "Common questions about checkout, payments, and receipts.", "faqs": [
        {"question": "Can a sale use more than one payment method?", "answer": "Yes. The POS supports split payments, such as part cash and part GCash. The recorded payment amounts must add up to the amount due before checkout can be completed."},
        {"question": "Why does the POS ask me to upload payment proof?", "answer": "A store can require proof for digital payments such as GCash, Maya, or bank transfers. When that setting is enabled, each digital payment entry needs its own uploaded proof before checkout."},
        {"question": "What does the Total quantity on the receipt mean?", "answer": "It is the sum of the quantities on the sale's item lines. Check the individual lines when a sale contains products measured in different units."},
        {"question": "Can I print a receipt again without creating another sale?", "answer": "You can reopen and print the existing sale receipt. Reprinting an existing receipt does not create another sale."},
    ]},
]


getting_started, organization, appearance, settings, approvals, checkout = REFERENCE
HELP_TOPICS = {
    "general": [getting_started, appearance, chapter("account-help", "Account and workspace",
        "Signing in and finding your tools",
        ("", "Why am I asked for a one-time code?",
         "Your sign-in policy may require another verification step. Follow the prompt and use the latest code. Never share it. If you lose access, contact your administrator."),
        ("", "Where are my application guides?",
         "Choose your business and assigned branch, then open Help & FAQ again. Available topics follow your current access. Contact your administrator if an expected application is missing."))],
    "store": [*STORE_CYCLE, dict(settings, routes=["stores:settings"]),
              dict(approvals, routes=["sales:approvals", "sales:invoice_series_list"]),
              dict(checkout, routes=["sales:pos"])],
    "business_admin": [dict(organization, routes=["organization:index"])],
    "collaboration": [chapter("mail-chat", "Mail and chat", "Communicate within your business",
        ("core:communications", "When should I use mail or chat?",
         "Use Mail for a message that needs a subject and a record. Use Chat for a short conversation. Check the selected business and recipients before sending."),
        ("core:communications", "Why is a colleague missing?",
         "Confirm the business in the top bar and search by name. Ask your administrator to verify the colleague’s active membership and access."))],
    "subscription": [chapter("owner-subscriptions", "Subscription requests and payments", "Manage the current plan",
        ("core:my_subscription", "When does my first paid term begin?",
         "After the administrator issues the initial-payment statement, submit your proof via My Subscription. Access stays inactive until verification starts the first billing term."),
        ("core:my_subscription", "How do I upgrade my plan?",
         "Open My Subscription, choose Compare plans, select the desired plan and submit the request. Your current plan remains in effect while the administrator reviews the request. If a charge is required, open the upgrade statement, submit proof and wait for verification."),
        ("core:my_subscription", "Will upgrading extend my subscription?",
         "A prorated upgrade changes access for the remainder of the current term after payment verification. It does not extend the term. A renewal statement extends one billing cycle."),
        ("core:my_subscription", "What do the request stages mean?",
         "Awaiting review means no payment is due yet. Awaiting payment means the statement is available. Under review means proof was submitted; do not pay again. Completed means the plan change was approved. Scheduled downgrades and cancellations take effect at term end."),
        ("core:my_subscription", "What if the payment proof is rejected?",
         "Review the rejection reason and provide the correct proof or transaction reference for the original payment. Never reuse a reference for another payment. Contact the administrator if you believe a payment was already recorded."))],
    "platform": [chapter("subscription-operations", "Subscription Operations Center", "Review requests and verify subscription payments",
        ("core:subscriptions", "How do I enroll a new paying business?",
         "Choose Businesses, select Enroll for the business, load a priced plan and issue an initial-payment statement. The business remains inactive until payment verification starts the first term. Manual enrollment is an audited exception."),
        ("core:subscriptions", "Where do I process a Business Owner upgrade?",
         "Open Subscriptions → Operations → Plan requests. Review the original and requested plans. Preview the prorated charge and issue the upgrade statement when eligible, prepare an agreed manual charge when automatic proration cannot establish the period, or approve a same-price revision. An exceptional manual approval must explicitly confirm a separately settled arrangement or waiver."),
        ("core:subscriptions", "How do I verify a payment?",
         "Open Operations → Payments to verify, check the proof and the actual receiving account, then approve. Upgrade payments switch the plan without extending the end date. Renewal payments extend the term. Never use a renewal to process an upgrade."),
        ("core:subscriptions", "What if a payment reference was already verified?",
         "Review the original statement linked in the duplicate warning. Reconcile the actual transfer, and reject an invalid submission with a clear reason. Do not remove a verified payment or change a genuine reference to bypass the check."),
        ("core:subscriptions", "When should I manually edit a subscription?",
         "Use Businesses → Manage for exceptional administrative changes, term management and access suspension, not to approve a pending owner request. The system blocks plan and end-date edits while a change is unresolved. Resolve it in Plan changes first."),
        ("core:subscriptions", "How do I handle downgrade or cancellation?",
         "Lower-cost plans or plans that remove coverage are scheduled at term end. Process scheduled transitions at the term boundary using process_subscription_changes --apply; review blocked requests in Scheduled. A renewal payment is required for the next term.")),
        chapter("deployment", "Applications, modules and plans", "Platform setup",
        ("core:modules", "Does publishing an application enable it for a business?",
         "Website listings publish descriptions, release stages and interest forms. They do not install code, assign staff or change subscriptions."),
        ("core:modules", "How do I make a deployed module available?",
         "Review the installed definitions in Module Management. Synchronize pending registry changes after reviewing dependencies. Check readiness, include the module and dependencies in a plan, then check the business subscription. A business administrator still assigns staff access."))],
}
