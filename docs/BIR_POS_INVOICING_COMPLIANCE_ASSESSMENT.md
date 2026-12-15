# Philippine BIR POS Invoicing Compliance Assessment

**Backlog:** ENH-281  
**Status:** Preliminary research — CPA/tax-specialist and taxpayer-specific BIR validation still required  
**Research date:** 14 December 2026  
**Scope:** The application's Philippine retail POS, invoice/receipt generation, store/branch and POS-terminal hierarchy, and possible hosted/multi-tenant deployment.

> **Important limitation:** This is an engineering requirements assessment, not legal or tax advice, a BIR ruling, an accreditation, or a declaration that the application or any customer deployment is BIR-compliant. Requirements depend on each taxpayer's registration, classification, tax types, business activities, registered branches, and BIR-issued approvals. Have a Philippine CPA/tax specialist and the taxpayer's RDO/Large Taxpayer Office confirm the applicable path before production invoicing.

## 1. Executive findings

1. **The primary sales document is an Invoice, not an Official Receipt.** Under the EOPT changes and RR No. 7-2024, an invoice is the principal evidence of a sale of goods or services. An Official Receipt/collection/payment receipt may be used as a supplementary proof of payment. The application should therefore call its primary customer document an **Invoice** (with an appropriate invoice subtype only when supported by the taxpayer's approved setup). Do not treat a payment receipt as a replacement for the invoice.
2. **Invoice issuance rules differ by taxpayer type.** VAT-registered persons issue a duly registered VAT Invoice for every sale regardless of amount. For other taxpayers, the general Section 237 rule includes a ₱500 threshold, issuance whenever the buyer requests an invoice regardless of amount, and an end-of-day aggregate rule for below-threshold sales. Confirm the current threshold and implementation details before encoding this as a universal POS rule.
3. **A printed POS invoice and an electronic invoice are not automatically the same thing.** RR No. 11-2025, as amended by RR No. 26-2025, and RMC No. 98-2026 define conditions for electronic invoices, including structured data, electronic delivery to the buyer, and data extractability/transmission. Printing a system-generated document alone does not make it an electronic invoice.
4. **The E-invoicing mandate is taxpayer-specific and time-sensitive.** RMC No. 98-2026 states that specified covered taxpayers, other than Micro taxpayers, must comply by **31 December 2026**. It separately distinguishes electronic invoice issuance from electronic sales reporting. The POS-only taxpayer category in RR No. 11-2025 has a separate condition tied to BIR establishment of the required system and further issuance. Do not assume every retail customer has the same obligation or that every customer is exempt.
5. **POS software accreditation/registration is a separate issue from e-invoice provider accreditation.** RMO No. 24-2023 covers POS systems and POS software generating invoices/receipts and prescribes an accreditation/registration process and functional requirements. Separately, BIR's 8 September 2025 advisory said it did not accredit EIS providers; only taxpayers mandated/notified to use EIS apply for EIS Certification and Permit to Transmit. The BIR's 2026 public advisory also cautions against claims of official ESP recognition. These are not interchangeable approvals.
6. **Issued invoice records must be controlled and retained.** RR No. 7-2024 requires preservation of books and accounting records for five years under the stated reckoning rule and that records be preserved intact, unaltered, and unmutilated. RMC No. 98-2026 says an issued electronic invoice must not be deleted, altered, or modified; corrections/adjustments are handled through separate documents referencing the original.

## 2. Primary legal and BIR references reviewed

The following official BIR / government materials were reviewed for this preliminary assessment:

- **Republic Act No. 11976 (Ease of Paying Taxes Act):** amendments to the Tax Code, including VAT invoice requirements and Section 237 invoice issuance rules. [LawPhil text](https://lawphil.net/statutes/repacts/ra2024/ra_11976_2024.html)
- **RR No. 7-2024:** registration and invoicing requirements under the EOPT Act; invoice contents, issuance thresholds, VAT presentation, statutory-discount information, POS/CAS footer/header data, and record preservation. [Official BIR PDF](https://bir-cdn.bir.gov.ph/BIR/pdf/RR%20No.%207-%202024.pdf)
- **RR No. 11-2025:** electronic invoice and electronic sales reporting requirements and taxpayer categories. [Official BIR digest](https://bir-cdn.bir.gov.ph/BIR/pdf/RR%2011-2025%20Digest.pdf)
- **RR No. 26-2025:** extends the electronic-invoice compliance period for the specified taxpayer groups to 31 December 2026. [Official BIR digest](https://bir-cdn.bir.gov.ph/BIR/pdf/RR%20No.%2026-2025%20Digest.pdf)
- **RMC No. 98-2026:** current BIR guidance reviewed for electronic invoice characteristics, covered taxpayers, deadline, PTI, branch coverage, downtime, and corrections. [Official BIR digest](https://bir-cdn.bir.gov.ph/BIR/pdf/RMC%20No.%2098-2026%20Digest.pdf)
- **RMO No. 24-2023:** accreditation and registration procedures for POS/CRM and other sales machines/software; technical/functional evaluation criteria. [Official BIR digest](https://bir-cdn.bir.gov.ph/local/pdf/RMO%20No.%2024-2023%20Digest%20FINAL.pdf)
- **BIR Public Advisory dated 8 September 2025:** cautions that BIR did not accredit EIS providers at that time and says only taxpayers mandated/notified to use EIS apply for EIS Certification and Permit to Transmit. [Official BIR advisory](https://bir-cdn.bir.gov.ph/BIR/pdf/Public%20Advisory%20-%20EIS%20Accredited%20Providers.pdf)
- **RMC No. 77-2024:** clarification of RR No. 7-2024 invoicing requirements, including the ₱500 threshold and VAT/non-VAT invoice issuance. [Official BIR digest](https://bir-cdn.bir.gov.ph/BIR/pdf/RMC%20No.%2077-2024%20Digest.pdf)

This list is not a guarantee that no later issuance or taxpayer-specific BIR notice changes the result. Recheck BIR issuances before implementation and customer onboarding.

## 3. Preliminary requirements for the printed principal invoice

### 3.1 Seller and branch identity

The invoice data must be tied to the taxpayer and registered place of business, not merely an arbitrary store label. RR No. 7-2024 identifies, among other items:

- Seller registered name as shown in the BIR Certificate of Registration.
- VAT or Non-VAT registration statement, followed by TIN and branch code.
- Registered business address where the invoice is used.
- Optional registered business/trade name in addition to the registered name, subject to the stated registration conditions.
- The word **Invoice** prominently, optionally with a descriptive subtype.

**Architecture implication:** retain the existing Business Entity (taxpayer identity) → Store/Branch → POS Terminal hierarchy. Do not assume each store is a separate taxpayer. Capture the actual registered taxpayer and branch identity used for the invoice. The existing internal Sale number must remain separate from the official invoice serial number.

### 3.2 Buyer details

The invoice must provide space for buyer registered name, registered business address, and TIN. For direct business-to-consumer sales to end users, buyer address and TIN are not required under RR No. 7-2024. Additional buyer information can be required for particular VAT transactions, including qualifying sales to VAT-registered buyers.

**Architecture implication:** support optional buyer identity on ordinary retail checkout, with explicit business-buyer details and rule-driven validation where applicable. Do not force every walk-in consumer to provide a TIN or address.

### 3.3 Transaction and item data

The invoice includes:

- Transaction date.
- Prominently shown serial number.
- Quantity, unit cost, and description of goods/properties or nature of service.
- Total amount of sale.
- VAT amount as a separate item when VAT-registered.
- Required sale classification and breakdowns for mixed VAT transactions.

**Architecture implication:** print from immutable transaction-time values, not current product names, current prices, or current store settings. Verify the saved Sale/SaleItem/Payment data before redesigning the template.

### 3.4 VAT and non-VAT presentation

For VAT invoices, the total amount paid or payable indicates that VAT is included, and the VAT amount is separately shown. The invoice must identify VAT-exempt and zero-rated sales as applicable. Mixed transactions require a clear breakdown of VATable sales, VAT amount, zero-rated sales, and VAT-exempt sales.

For non-VAT taxpayers, the invoice must indicate the applicable Non-VAT/EXEMPT wording and any required percentage-taxable versus exempt breakdown for the relevant taxpayer/transaction category.

**Architecture implication:** the invoice must reflect the tax classification and tax calculation actually stored for each sale line. Do not infer tax category from a product label or recalculate historical tax using current settings. Any tax calculation changes require separate analysis and regression tests.

### 3.5 Statutory discounts

RR No. 7-2024 requires additional invoice fields for transactions involving Senior Citizens, PWDs, National Athletes and Coaches, Solo Parents, and Medal of Valor awardees/dependents, including the applicable ID number, detailed discount and VAT-exemption amounts, and signature where required (with stated online/mobile signature exception).

**Architecture implication:** current POS audit identified that statutory discount values are not yet fully populated in line preparation. This is a separate critical workstream (ENH-286); do not merely add blank receipt labels and claim compliance. Validate eligibility, discount computation, allocation, VAT treatment, mixed-item cases, and required buyer details first.

### 3.6 POS-generated invoice identification and reprints

RR No. 7-2024 specifies additional data for invoices generated from CRM/POS/other similar machines or software, including Machine Identification Number (MIN), machine serial number or applicable hard-disk/software-license identifier, a prominent **REPRINT** label for reprinted invoices, and the BIR Final Permit to Use (PTU) number in the bottom portion. Other system-generated invoice categories have their own PTU/ACCN and series-range details.

**Architecture implication:** these values must come from the taxpayer's actual BIR registration/approval documents and the deployed system/machine configuration. Do not invent MIN, PTU, ACCN, approved series, or machine identifiers. A reprint must never consume a new invoice number or look like an original issuance.

## 4. POS software accreditation and registration

RMO No. 24-2023 covers POS systems, including POS software, and other sales machines/software that generate invoices/receipts. It describes accreditation and registration through the Enhanced eAccReg process. The order's evaluation criteria include accumulated grand total sales, tamper-free operation, activity/transaction logs, non-volatile memory, e-journal/audit journal, sales readings, backend reports, sequential accountable document series, reprint functionality, push functionality, verification/validation seal, data retention, and sales-data transmission.

This has major product implications. The software cannot assume that a customer may simply install the application and issue BIR invoices. Each deployment's taxpayer-user approvals and the vendor/developer's obligations must be mapped and confirmed.

**Open validation item:** review current amendments and clarifications, including RMC No. 72-2025 on CRM/POS accreditation-certificate expiration, and confirm the current process with BIR/eAccReg and a qualified adviser. RMO No. 24-2023 is a baseline reference, not a complete current accreditation determination.

## 5. Electronic invoicing and reporting

### 5.1 Who may be covered

RR No. 11-2025 and RMC No. 98-2026 identify categories including:
- Certain e-commerce/internet transaction taxpayers (Micro taxpayers are excluded from the mandatory e-invoice requirement described in RMC No. 98-2026).
- Taxpayers under the Large Taxpayers Service.
- Taxpayers classified as Large Taxpayers under the EOPT Act and RR No. 8-2024.
- Taxpayers using CAS/CBA with electronic invoicing and other invoicing software.
- Other taxpayers as may be required by the Commissioner.

RR No. 11-2025 separately discusses POS users and other categories whose mandate is tied to establishment of a BIR system and further issuance. RMC No. 98-2026 must be read with those provisions; a CPA/tax specialist must determine how the customer's exact POS deployment and taxpayer classification fit the current rules.

### 5.2 Deadline and scope

RMC No. 98-2026 states that the covered taxpayer groups specified in that circular, except Micro taxpayers, must comply on or before **31 December 2026**. For registered branch offices, the requirement applies to the taxpayer as a whole, including head office and all branches, when the taxpayer is covered.

### 5.3 What qualifies as an electronic invoice

RMC No. 98-2026 describes an electronic invoice as one that:
- Is generated by duly registered, approved, or accredited accounting/invoicing software/system in a structured electronic format.
- Is electronically generated and transmitted to the buyer in digital form (for example, email, online viewing, QR code, mobile app, or web platform).
- Has invoice data that can be electronically extracted, processed, and transmitted to the BIR for electronic sales reporting.

A system-generated invoice printed on paper without the required electronic issue/transmission and data-reporting capability is not thereby an electronic invoice; it is treated under the applicable non-electronic invoicing rules. A printed copy may still be furnished to the buyer where permitted.

### 5.4 E-invoice issuance versus electronic sales reporting

RMC No. 98-2026 expressly separates the obligation to issue electronic invoices from the obligation to comply with electronic sales reporting. The latter applies when BIR issues the implementing policies, guidelines, and procedures for that purpose. Do not assume that a printable invoice or an internal JSON export satisfies either obligation.

### 5.5 PTI and downtime

Taxpayers required to issue electronic invoices must secure a BIR Permit to Issue (PTI) Electronic Invoice before generating/issuing them through the approved compliant software/system. The PTI identifies the approved software/system and its coverage; a change in identity, name, platform, or core system details may require a new or amended PTI.

For downtime or technical failures, RMC No. 98-2026 describes use of a manual invoice duly authorized by BIR. After restoration, the manually issued invoices are to be replaced with corresponding electronic invoices bearing the manual invoice reference numbers. The POS must not silently skip invoicing during an outage.

### 5.6 Corrections

RMC No. 98-2026 says an issued electronic invoice must not be deleted, altered, or modified. Corrections/adjustments use separate documents referencing the original; a decrease uses an authorized Credit Note/Memo, while an increase requires a new electronic invoice. Detailed sales-adjustment rules are subject to separate BIR issuance.

**Architecture implication:** preserve immutable issued invoice snapshots, original invoice references, adjustment documents, transmission status, retries, acknowledgements, and downtime/manual-invoice reconciliation. This is future architecture work, not part of a cosmetic receipt redesign.

## 6. Record retention and auditability

RR No. 7-2024 states a five-year preservation period for books of accounts and other accounting records, reckoned from the day following the deadline for filing the return (or actual filing date when filed late) for the taxable year when the last entry was made. Corresponding invoices and source documents are included. Records must be preserved intact, unaltered, and unmutilated; longer preservation may apply in specified pending cases.

**Architecture implication:** do not delete issued sales/invoices as a normal correction path. Keep audit events, invoice snapshots, original/duplicate history, and links between sales, returns/refunds, and adjustment documents. Confirm retention policy with the taxpayer's accountant and any other applicable law.

## 7. Product gaps and work sequencing

| Area | Preliminary finding | Backlog |
|---|---|---|
| Taxpayer/branch identity | Business Entity → Store/Branch foundation exists; BIR registration fields and document evidence need review | ENH-282 |
| Invoice document type and serial | Internal Sale reference exists; official invoice series, approved ranges, and terminal/branch controls need design | ENH-283 |
| Buyer data | Customer model exists; invoice-specific registered name/address/TIN and conditional validation need review | ENH-284 |
| VAT/tax breakdown | POS supports VAT-inclusive/exclusive pricing and product tax type; receipt breakdown and historical transaction snapshots need audit | ENH-285 |
| Statutory discounts | Audit identified discount amounts initialized to zero in line preparation; computation and documentation need a dedicated implementation | ENH-286 |
| Reprints/retention | Explicit REPRINT and immutable issued invoice snapshot need implementation | ENH-287 |
| Voids/returns/refunds | Adjustment documents and immutable original invoice linkage need review | ENH-288 |
| Electronic invoice | Applicability, structured format, digital delivery, PTI, BIR interface/reporting, and outage handling need separate design | ENH-289 |
| POS/CAS approvals | Current product/vendor and taxpayer-user approval path must be verified; don't market as accredited/approved | ENH-290 |
| Print redesign | Defer until requirements and source data are settled | ENH-292 |

## 8. Questions requiring CPA/tax-specialist and BIR confirmation

Before calling the invoice implementation compliant or enabling production issuance, obtain written answers for:

1. Which taxpayer classifications and business activities are supported by the product's intended customer base (Micro/Small/Medium/Large; VAT/non-VAT; e-commerce; LTS; CAS/POS software)?
2. For the specific customer, is the application treated as POS software subject to RMO No. 24-2023 accreditation/registration, a component of CAS, other invoicing software, or more than one category? What approvals/AC/PTU/registration are required for vendor and taxpayer-user?
3. How does RMC No. 98-2026 apply to a retail taxpayer using this POS, particularly where the taxpayer is not otherwise in the listed covered categories but uses POS software?
4. What is the customer's current approved invoice series, range, reset counter (if any), MIN, PTU/ACCN, terminal/machine identifiers, and branch coverage?
5. What current buyer-information thresholds and required invoice annotations apply to the customer's transaction types?
6. Which tax types, VAT classifications, discounts, and statutory-benefit scenarios must be supported?
7. What BIR-authorized manual invoice process and reconciliation method must be followed during system or connectivity downtime?
8. What retention, backup, audit export, and adjustment-document rules apply to this taxpayer and deployment?

## 9. Engineering guardrails

- Never claim the application is BIR-accredited, BIR-approved, BIR-certified, or compliant without the exact applicable approval and verified scope.
- Never invent or default taxpayer TIN, branch code, PTU, MIN, ACCN, approved invoice range, or BIR authorization details.
- Keep Business Entity (taxpayer) separate from Store/Branch (registered location) and POS Terminal (machine/session).
- Keep internal sale IDs separate from official invoice serials.
- Do not alter or delete issued invoice records; use controlled adjustment documents and audit links.
- Do not equate a browser-printed receipt with an electronic invoice.
- Keep the ordinary browser print path as the current presentation baseline, but do not treat it as a substitute for machine/software accreditation or e-invoicing obligations.
- Keep tax calculation changes separate from template work and add regression tests before changing them.

## 10. Assessment status

**ENH-281 remains In Progress.** Preliminary official-source research is documented. It is not complete until current issuance checks, CPA/tax-specialist validation, and taxpayer-specific BIR/eAccReg confirmation have been obtained. Once those are available, update this assessment and mark the requirements that can safely proceed to ENH-282 through ENH-290.


## 11. Subsequent BIR developments reviewed on 14 December 2026

The initial research must be read together with later 2026 issuances:

- **RR No. 6-2026**, published by BIR on 1 October 2026, amended RR No. 7-2024 Section 6(B) to require the amount of Creditable Withholding Tax (CWT), **if applicable**, to be shown as a separate invoice item. It also addresses the transitional use of existing unused/unissued invoices. [BIR 2026 issuances index](https://www.bir.gov.ph/whats-new) · [RR No. 6-2026 text copy](https://assets.kpmg.com/content/dam/kpmgsites/ph/pdf/InTAX/2026/RR-No-6-2026.pdf)
- **RMC No. 112-2026**, dated 22 October 2026, clarifies that CWT is shown only when the transaction is actually subject to withholding under applicable law; B2B status alone does not automatically trigger it, and ordinary B2C sales generally are not subject. It requires POS/CRM/CAS and other invoicing software to incorporate a CWT field in invoice configuration. A later determination/correction is documented by a registered Credit Memo referencing the original invoice. [BIR 2026 RMC index](https://www.bir.gov.ph/2026-Revenue-Memorandum-Circulars)
- **RR No. 7-2026** also appears in BIR's current What's New index and concerns the burden-sharing agreement for establishments claiming Senior Citizen discounts as a tax deduction. Its detailed impact belongs in ENH-286 and must be reviewed before implementing statutory discount workflows. [BIR What's New](https://www.bir.gov.ph/whats-new)

**Engineering consequence:** the future invoice configuration must include an optional CWT amount/line and must not assume every B2B sale is subject to CWT. Do not calculate or deduct CWT merely because a customer is a business. The applicability rules and any credit memo workflow require CPA validation. These later issuances do not change the seller identity mapping described in Section 3.1, but they do change the complete invoice requirements.
## 12. Repository implementation review — 15 December 2026

The following observations were made by inspecting the current `master` source. They describe the implementation, not a taxpayer's actual registration documents or a legal conclusion.

### 12.1 Existing seller identity foundation

- `BusinessEntity` represents the registered taxpayer and currently stores internal code, registered name, optional business/trade name, TIN, VAT/non-VAT/unspecified registration status, and a registered-address set (address, city, province, postal code).
- `Store` represents a branch/location and stores its assigned `BusinessEntity`, BIR branch code, head-office flag, and branch address/contact fields. A uniqueness constraint prevents duplicate non-empty branch codes for the same entity; head-office ownership is also database-constrained.
- `POSTerminal` is store-scoped and has fields for MIN, machine serial number, and software license number. The POS terminal lease workflow is now implemented separately from the registration data.
- Business Entity and Store configuration is restricted to users with `accounts.manage_settings`; changes are recorded through the audit service.

### 12.2 Gaps and risks observed in current code

1. **Receipt identity fallback is not safe for official invoice issuance.** `apps/sales/views.py` currently falls back to `store.name` when no Business Entity is assigned, and falls back to legacy `store.tin` when the entity TIN is blank. Those fallbacks may be useful for legacy display, but must not silently qualify a store to issue an official invoice.
2. **Registered address fields are not used consistently.** The receipt seller context uses the Store address/city/province/postal code (branch-level location), while `BusinessEntity.registered_address`, `registered_city`, `registered_province`, and `registered_postal_code` are not used in that context. Confirm the exact registered address for each issuing location and distinguish head-office and branch registration details.
3. **Registration status can remain unspecified.** `BusinessEntity.tax_registration_status` defaults to `unspecified`, and the current form does not require the user to resolve it before receipt rendering. VAT/non-VAT wording must be based on verified registration status, not a guessed default.
4. **TIN and branch-code checks are minimal.** The forms trim whitespace, but do not validate values against the taxpayer's Certificate of Registration or BIR registration records. Do not introduce a rigid TIN-format assumption without checking current BIR formats and legacy cases.
5. **No registration-document evidence or verification workflow is present.** The current entity/store records do not record who checked the COR/branch registration, when it was checked, or which supporting document/version was reviewed. Consider a controlled verification state and private supporting-document reference in ENH-282, with audit history and least-privilege access.
6. **Historical seller identity is not snapshotted on Sale.** The receipt view reads the current BusinessEntity and Store fields when displaying an old sale. A later edit to the registered name, TIN, tax status, or branch address could therefore change the seller details shown on a historical reprint. ENH-287 must preserve an immutable issuance-time seller snapshot before official invoice issuance is enabled.
7. **The current printed document is still labelled Receipt.** `templates/sales/receipt.html` displays `Receipt` and the internal `Sale.number`; there is no separate official invoice serial or invoice lifecycle. Keep the internal sale reference, but do not present it as an approved invoice serial.
8. **Terminal registration data is not yet printed or tied to an approval record.** The terminal fields exist, but there is no taxpayer/branch/terminal-scoped PTU/ACCN/approval record or controlled link to the actual approval document and its scope. Never print these identifiers merely because a text field has been populated.

### 12.3 Recommended implementation order

- ENH-282: verify and complete taxpayer and branch identity; define the authoritative source for each field; add a controlled verification state and evidence reference; prevent official invoice issuance when mandatory identity data is missing or unverified. Preserve a safe non-invoice operational receipt path only if legally appropriate and clearly labelled.
- ENH-283: design official invoice type and accountable serial allocation separately from `Sale.number`; scope and lock series according to actual BIR approval and branch/terminal requirements.
- ENH-287: add immutable issuance-time seller, buyer, terminal/approval, line, tax, and invoice snapshots; ensure reprints do not consume a new serial and are visibly identified.
- ENH-285 and ENH-286: complete VAT, CWT, mixed-tax, statutory discount and rounding rules before final invoice presentation.
- ENH-290: determine the product/vendor and taxpayer-user accreditation/registration path before offering production invoice issuance.

### 12.4 CWT invoice-field update — RR No. 6-2026 and RMC No. 112-2026

RR No. 6-2026 amended the mandatory invoice information to include a separate Creditable Withholding Tax (CWT) amount where applicable. RMC No. 112-2026 clarifies that the CWT notation is transaction-dependent; do not infer withholding solely because the buyer is a business. The BIR's 22 October 2026 public release states that:

- CAS, CBA, and other electronic invoicing systems covered by mandatory electronic invoicing must incorporate the CWT functionality by 31 December 2026, unless a later date is prescribed.
- Existing CRM/POS and other invoicing systems not yet covered by mandatory electronic invoicing have until 31 March 2027 to complete the CWT modifications, subject to an earlier subsequent BIR deadline.
- During the applicable transition, a transaction actually subject to CWT must show the prescribed withholding-tax phrase and amount on the invoice. After the applicable deadline, the CWT field/phrase must appear on every system-generated invoice and may be blank or marked N/A/0.00 when withholding does not apply.

**Engineering implication:** include configurable CWT presentation and transaction-level applicability in invoice design. Do not calculate or deduct CWT from the sale total merely because a customer is B2B. The CWT determination, tax base/rate, and accounting treatment require CPA validation. This is a separate amount/presentation concern from the customer payment and POS split-payment records.

Official sources: [BIR RR No. 6-2026 and 2026 Revenue Regulations index](https://www.bir.gov.ph/2026-Revenue-Regulations); [BIR RMC No. 112-2026 / 2026 RMC index](https://www.bir.gov.ph/2026-Revenue-Memorandum-Circulars); [BIR media release on the CWT transition dates, 22 October 2026](https://bir-cdn.bir.gov.ph/BIR/pdf/PR122OCT2226.pdf).

### 12.5 E-invoicing and ESP status refresh

RMC No. 110-2026 now prescribes accreditation and continuing requirements for Electronic Invoicing Service Providers (ESPs). The BIR's 2026 public advisory states that, as of 14 September 2026, no entity had been accredited, authorized, certified, recognized, or endorsed as an official BIR ESP. A later BIR tax advisory extended the application deadline for ESP accreditation to 1 December 2026. Do not select or market a third-party ESP as BIR-recognized without checking the current official BIR list and the provider's actual accreditation status.

Official sources: [BIR 2026 Revenue Memorandum Circulars index (RMC Nos. 110 and 112)](https://www.bir.gov.ph/2026-Revenue-Memorandum-Circulars); [BIR Tax Advisory — ESP application deadline extension](https://bir-cdn.bir.gov.ph/BIR/pdf/SIGNED%20TAX%20ADVISORY%20ESPS-REDACTED.pdf).

### 12.6 Assessment outcome

ENH-281 remains **In Progress**. The existing architecture has a useful taxpayer → branch → terminal foundation, but the current receipt rendering still has legacy fallbacks and reads mutable current identity data. No code changes were made in this review. ENH-282 should be the next implementation item, but official invoice issuance must remain gated until the applicable taxpayer data, approval scope, invoice serial, and immutable issuance snapshot are verified.
