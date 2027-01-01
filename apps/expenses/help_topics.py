"""Operational expense help, shown only for authorized workspace links."""
from apps.core.help_registry import chapter

HELP_TOPICS = {
    "store": (
        chapter("personnel-expense-requests", "Submit and monitor expense requests", "Personnel and authorized business managers",
                ("expenses:request_list", "Where do I submit an expense request?",
                 "Open Expenses → Expense requests. Select the category, payee, amount and description, then submit. You do not need permission to view treasury accounts. Your existing Expenses view and create actions control access. Approval and actual payment are handled by authorized personnel in Funds & Treasury."),
                ("expenses:request_list", "How do I check whether my expense was paid?",
                 "Filter your requests by Pending approval, Approved, Rejected or Paid. Approved means waiting for payment, not deducted funds. Paid requests link to an expense record. Only personnel explicitly granted branch request monitoring can view other requesters in the selected branch."),
                ("expenses:expense_list", "What do the expense record statuses mean?",
                 "Paid means the expense has a linked Treasury or POS drawer payment. Recorded only means a manual or historical record has no linked payment; it does not establish that the expense is unpaid. Filter by status in Expense records. Pending approval, approved and rejected requests stay in Expense requests and do not enter the expense register.")),
    ),
}
