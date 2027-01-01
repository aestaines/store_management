from apps.core.help_registry import chapter

HELP_TOPICS = {
    "accounting": (
        chapter("obligations-ap", "Monitor and settle supplier obligations", "Authorized finance personnel",
                ("obligations:payables", "How are accounts payable calculated?",
                 "Open Accounts payable. Received purchase value less recorded supplier returns and payments gives each order balance. Set an agreed due date to include the order in overdue aging. Select Pay from treasury only for a new verified payment; previously recorded payments already reduce the balance.")),
        chapter("obligations-ar", "Register and collect customer obligations", "Authorized finance personnel",
                ("obligations:receivables", "How do I track customer credit?",
                 "Register only a verified unpaid external invoice or opening balance for a business customer, including the document reference and due date. Do not enter paid POS sales or duplicate a linked POS credit sale. Record actual partial or full collections into the receiving treasury account; each collection reduces the debt once.")),
    ),
}
