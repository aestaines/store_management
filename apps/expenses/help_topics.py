"""Operational expense help, shown only for authorized workspace links."""
from apps.core.help_registry import chapter

HELP_TOPICS = {
    "store": (
        chapter("personnel-expense-requests", "Submit and monitor expense requests", "Personnel and authorized business managers",
                ("expenses:request_list", "Where do I submit an expense request?",
                 "Open Expenses → Expense requests. Select the category, payee, amount and description, then submit. You do not need permission to view treasury accounts. Your existing Expenses view and create actions control access. Approval and actual payment are handled by authorized personnel in Funds & Treasury."),
                ("expenses:request_list", "How do I check whether my expense was paid?",
                 "Filter your requests by Pending approval, Approved, Rejected or Paid. Approved means waiting for payment, not deducted funds. Paid requests link to an expense record. Only personnel explicitly granted branch request monitoring can view other requesters in the selected branch.")),
    ),
}
