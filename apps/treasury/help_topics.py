"""Shared treasury help, filtered by the existing help registry."""
from apps.core.help_registry import chapter

HELP_TOPICS = {
    "accounting": (
        chapter("treasury-funding", "Manage funding accounts", "Owners and authorized finance staff",
                ("treasury:index", "How is the Funds & Treasury workspace organized?",
                 "Start with Overview for branch balances and recent movements. Use Accounts to manage cash, bank and wallet accounts; Funding for outside receipts; Transfers to move funds; Collections & deposits to import verified POS cash; Reconciliation to compare recorded and actual balances; and Transactions to search the ledger. Authorized personnel also see Expense requests. Tabs depend on your permissions."),
                ("treasury:index", "Where does the money for expenses come from?",
                 "Create a cash safe, petty cash, bank or wallet account for the selected branch. Record verified opening cash, owner contributions, loan proceeds or other external receipts. Import verified POS collections or matched deposits rather than entering them again as external funding."),
                ("treasury:index", "How do I monitor and reconcile available funds?",
                 "Review the account balances and journal. Transfers move funds between accounts without creating revenue or expenses. Record actual cash counts or statement balances and investigate differences; a reconciliation does not silently change account balances.")),
        chapter("treasury-expenses", "Request, approve and pay expenses", "Requesters, independent reviewers and payers",
                ("treasury:expense_list", "How does an expense get funded?",
                 "Submit an expense request for a business category, payee, reason and amount. An independently authorized reviewer approves or rejects it. A payer selects an account containing enough funds, records the payment reference and optionally attaches the receipt. Only the successful payment posts the expense to reports."),
                ("treasury:expense_list", "Can a cashier pay an expense from POS?",
                 "The reviewer must explicitly allow drawer payment. A cashier with the applicable treasury and POS permissions opens the shift menu, selects the approved expense and confirms the payout from their current drawer. The expense reduces expected drawer cash and is recorded once; do not create a second expense.")),
    ),
}
