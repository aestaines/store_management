"""Shared treasury help, filtered by the existing help registry."""
from apps.core.help_registry import chapter

HELP_TOPICS = {
    "accounting": (
        chapter("treasury-funding", "Manage funding accounts", "Owners and authorized finance staff",
                ("treasury:index", "How is the Funds & Treasury workspace organized?",
                 "Start with Overview for branch balances and recent movements. Use Accounts to manage cash, bank and wallet accounts; Funding for outside receipts; Transfers to move funds; Collections & deposits to import verified POS cash; Reconciliation to compare recorded and actual balances; and Transactions to search the ledger. Authorized finance personnel also see Expense approvals & payments. Tabs depend on your permissions."),
                ("treasury:index", "Where does the money for expenses come from?",
                 "Create a cash safe, petty cash, bank or wallet account for the selected branch. Record verified opening cash, owner contributions, loan proceeds or other external receipts. Import verified POS collections or matched deposits rather than entering them again as external funding."),
                ("treasury:index", "How do I monitor and reconcile available funds?",
                 "Review the account balances and journal. Transfers move funds between accounts without creating revenue or expenses. Record actual cash counts or statement balances and investigate differences; a reconciliation does not silently change account balances.")),
        chapter("treasury-expenses", "Request, approve and pay expenses", "Requesters, owners, authorized reviewers and payers",
                ("treasury:expense_list", "How does an expense get funded?",
                 "Submit an expense request through Expenses for a business category, payee, reason and amount; approved Treasury-only installations can still use the existing request form. An authorized independent reviewer approves or rejects it. The current primary owner may approve their own request; that decision is recorded as owner self-approved. A payer selects an account containing enough funds, records the payment reference and optionally attaches the receipt. Only the successful payment posts the expense to reports."),
                ("treasury:expense_list", "Why do I see Add expense instead of Request expense?",
                 "The separate Expenses register retains legacy records. Once Funds & Treasury is enabled, entitled for your selected branch and its expense pages and capabilities are prepared, Request expense opens the operational request workspace under Expenses. Create a funding account in Funds & Treasury, record verified funds, then review and pay the submitted bill in Funds & Treasury. Do not enter the same expense twice."),
                ("treasury:expense_list", "Can a cashier pay an expense from POS?",
                 "The reviewer must explicitly allow drawer payment. A cashier with the applicable treasury and POS permissions opens the shift menu, selects the approved expense and confirms the payout from their current drawer. The expense reduces expected drawer cash and is recorded once; do not create a second expense.")),
    ),
}
