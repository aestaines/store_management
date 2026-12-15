from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render


def home(request):
    if request.user.is_authenticated:
        return redirect("dashboard:index")
    return render(request, "landing.html")


@login_required
def help_center(request):
    """Show practical help for the workflows currently available in the system."""
    sections = [
        {
            "id": "getting-started",
            "title": "Getting started",
            "description": "Basic guidance for using the store management system.",
            "faqs": [
                {"question": "Where should I start when setting up a store?", "answer": "Ask your Store Owner or administrator to confirm the business and store details, configure warehouses and POS terminals, set up staff access, and review product and tax settings before processing live sales."},
                {"question": "Why do I see different menu items from another user?", "answer": "Menu items are shown according to your assigned role and permissions. Contact your Store Owner or administrator if you need access to a task that is part of your job."},
            ],
        },
        {
            "id": "store-settings",
            "title": "Store settings and VAT",
            "description": "Understand how store tax and payment settings affect daily operations.",
            "faqs": [
                {"question": "What happens when Product prices include VAT is enabled?", "answer": "When enabled, the selling price of a VATable product is treated as already including VAT. The POS extracts the VAT portion from that price; it does not add VAT on top. For example, a VAT-inclusive price of ₱112 at 12% contains ₱100 VATable sales and ₱12 VAT."},
                {"question": "What happens when Product prices include VAT is disabled?", "answer": "When disabled, the selling price of a VATable product is treated as before VAT. The applicable VAT is added during checkout. For example, ₱112 plus 12% VAT results in ₱125.44."},
                {"question": "Does changing the VAT-inclusive setting change product prices?", "answer": "No. The setting changes how prices are interpreted for future sales; it does not automatically edit catalog selling prices. Completed sales retain the tax-pricing mode recorded when the sale was created."},
                {"question": "Does the VAT rate change a product from VAT-exempt or zero-rated to VATable?", "answer": "No. The product's tax classification determines whether it is VATable, zero-rated, or exempt. The store VAT rate applies to VATable products only."},
            ],
        },
        {
            "id": "pos-sales",
            "title": "POS and sales",
            "description": "Common questions about checkout, payments, and receipts.",
            "faqs": [
                {"question": "Can a sale use more than one payment method?", "answer": "Yes. The POS supports split payments, such as part cash and part GCash. The recorded payment amounts must add up to the amount due before checkout can be completed."},
                {"question": "Why does the POS ask me to upload payment proof?", "answer": "A store can require proof for digital payments such as GCash, Maya, or bank transfers. When that setting is enabled, each digital payment entry needs its own uploaded proof before checkout."},
                {"question": "What does the Total quantity on the receipt mean?", "answer": "It is the sum of the quantities on the sale's item lines. Check the individual lines when a sale contains products measured in different units."},
                {"question": "Can I print a receipt again without creating another sale?", "answer": "You can reopen and print the existing sale receipt. Reprinting an existing receipt does not create another sale."},
            ],
        },
    ]
    return render(request, "core/help_center.html", {"sections": sections})
