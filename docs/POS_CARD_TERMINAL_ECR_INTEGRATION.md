# POS Card Terminal / ECR Integration — Design and Delivery Plan

> Status: Planned. This document records the agreed product direction; it does not mean that a payment terminal is currently connected or that any provider has been selected.

## 1. Objective

Integrate physical bank-card payment terminals with the Django POS so the cashier does not have to re-enter the sale amount on a separate terminal or manually mark an unconfirmed card payment as successful.

The POS remains the system of record for the sale. A supported terminal/payment provider processes the card transaction and returns a verifiable result to the POS.

## 2. Target cashier workflow

1. Cashier scans/adds products and proceeds to checkout.
2. Cashier selects **Card** and enters or allocates the amount as part of the existing split-payment workflow.
3. POS creates a unique payment attempt and sends the exact amount, currency, terminal identifier and transaction reference to the configured terminal integration.
4. Customer taps, inserts or swipes their card on the certified terminal, following the provider's supported cardholder flow.
5. Terminal/provider processes the payment.
6. POS receives a provider-authenticated result and records the outcome, provider transaction ID, authorization/reference details and timestamps.
7. Only a confirmed approval may satisfy the card portion of checkout. A decline, cancellation, timeout or unknown result must not be treated as paid.
8. POS completes the sale only when all payment portions satisfy the existing checkout rules.

The cashier should not type the amount a second time or manually declare an unverified card transaction successful.

## 3. Scope and provider strategy

- Build a provider-independent terminal integration layer with one adapter per supported provider/model/protocol.
- Evaluate Maya Terminal first as the candidate for a pilot because an ECR integration path has been identified for investigation.
- Consider BDO, BPI and other Philippine acquiring/payment providers after obtaining their current merchant/ECR integration specifications.
- Do not assume that every terminal model from a provider supports ECR integration, or that USB, serial, LAN, Bluetooth or cloud connectivity is available on every model.
- Provider, terminal model, firmware, merchant account eligibility, supported connection method, certification and commercial terms must be confirmed before implementation.
- Do not hardcode provider-specific behavior into the core checkout service.

## 4. Proposed architecture

### POS application

- Existing Django POS remains responsible for cart totals, tax, discounts, split-payment allocation, sale creation and authorization.
- Add a payment orchestration/service boundary that creates and tracks terminal payment attempts.
- Add a provider adapter interface for initiate, query/status, cancel where supported, and parse/validate provider responses.
- Persist terminal configuration at the appropriate store/register scope, with secrets stored outside ordinary database fields or encrypted using an approved secrets mechanism.
- Keep provider-specific device communication out of Django request workers when the vendor requires a local device bridge or persistent connection.

### Device communication options to evaluate

- Local bridge/agent: a signed, managed local service communicates with a USB/serial/LAN terminal and exposes a restricted local interface to the POS.
- Provider cloud/API: Django backend communicates with the provider's supported API and correlates callbacks/webhooks or status queries.
- Vendor SDK/service: use only the provider's supported SDK and deployment model.

Choose the transport only after reviewing the exact provider terminal integration kit. Do not build against guessed serial commands or undocumented protocols.

### Core records to consider during detailed design

- Terminal device/configuration: provider, model, merchant/store/register association, connection mode, enabled state and non-secret device metadata.
- Payment attempt: sale/cart correlation, unique idempotency key, amount, currency, status, provider, terminal, initiated/updated timestamps and safe error details.
- Provider transaction result: provider transaction ID, authorization code/reference, response code, approval status and settlement/reconciliation identifiers where supplied.
- Device health/connection status and last-seen information, without exposing secrets.

Finalize model names and relationships only after inspecting the current payment models and the selected provider's contract.

## 5. Payment state and safety rules

Use explicit states such as **created**, **sent**, **awaiting customer**, **approved**, **declined**, **cancelled**, **timed out/unknown**, and **reconciliation required**. Map provider-specific statuses carefully; do not assume a network timeout means the card was declined.

Required safeguards:

- Generate a unique idempotency/correlation key for every payment attempt.
- Never blindly resend a charge after an uncertain timeout. Query the provider/terminal for the original attempt first; if status cannot be determined, block duplicate charging and require a safe recovery/reconciliation path.
- Verify callback/webhook signatures or use the provider's authenticated status-query mechanism.
- Validate amount, currency, merchant, terminal, transaction ID and sale/payment correlation before accepting approval.
- Prevent one provider approval from being applied to two sales or two split-payment rows.
- Handle duplicate, delayed and out-of-order callbacks idempotently.
- Do not mark a payment successful based only on a browser message, cashier action, local bridge response that is not authenticated, or an unverified terminal display.
- Do not complete checkout on decline, customer cancellation, or unresolved/unknown status.
- Record audit events for initiation, approval, decline, cancellation, manual recovery and reconciliation actions.
- Preserve the existing checkout idempotency, stock reservation, split-payment, return/refund and store/branch authorization rules.

## 6. Card-data security

- The certified terminal and payment provider must capture and process card credentials.
- The POS must not store full PAN, CVV/CVC, PIN, track data or other sensitive authentication data.
- Store only the minimum provider transaction metadata needed for receipts, support, audit and reconciliation.
- Use encrypted transport, least-privilege credentials, secret rotation and restricted device pairing.
- Review provider security requirements and applicable PCI DSS responsibilities with the acquirer/provider before production.
- Never log secrets, full card data, PIN data or sensitive payloads.

## 7. Failure and recovery behavior

| Situation | Required POS behavior |
|---|---|
| Terminal unavailable before initiation | Do not create a successful card payment; offer a clear retry or permitted alternative payment method. |
| Customer declines/cancels | Mark attempt declined/cancelled; leave the sale unpaid for that amount. |
| Provider declines | Show a safe, understandable result; allow a new attempt without duplicating the old one. |
| Timeout after request sent | Mark outcome unknown/pending; query original attempt before retrying. Do not create a second charge blindly. |
| Duplicate callback/response | Process once; preserve one payment result. |
| Late approval after POS timeout | Reconcile against the original attempt and sale; never attach it to a different sale. |
| POS/browser refresh or reconnect | Recover attempt status from the server/provider, not browser-only state. |
| Local bridge/device disconnect | Show disconnected state; retain attempt correlation and use safe status recovery. |
| Approved card payment but remaining split amount unpaid | Keep checkout incomplete until all payment portions are resolved; define safe reversal/void handling with the provider. |
| Sale completion response lost | Use existing checkout idempotency and payment-attempt correlation to avoid duplicate sale/payment creation. |

Manual fallback must be explicit and auditable. If a card was actually charged but the POS cannot confirm it, staff must not simply record a second manual card payment; the original attempt must be checked and reconciled first.

## 8. Refunds, voids and settlement

- Confirm whether the provider supports voids, reversals and refunds through the same terminal/API, and the time limits/authorization required.
- Link every refund/void to the original provider transaction and original sale/payment.
- Do not represent a POS return as a completed bank/card refund until the provider confirms it.
- Provide reconciliation between POS card payments/refunds and provider/acquirer settlement reports.
- Account for tips, partial approvals, surcharge rules, installment options or other provider-specific features only if explicitly supported and legally/commercially approved.

## 9. Configuration and operations

Expected administrative capabilities, subject to provider requirements:

- Enable/disable integration per store/register.
- Assign a specific terminal to the correct store and POS terminal/register.
- Validate provider credentials and device pairing without exposing secrets.
- Display connection/health status and last successful communication.
- Restrict setup, reassignment, testing and manual recovery to authorized roles.
- Maintain an audit trail for configuration and terminal changes.
- Define behavior when a terminal is shared, replaced, offline or moved to another branch.

Do not confuse the physical payment terminal with the application's existing POS terminal lease. They are related but separate resources: the POS lease controls who owns the register session; the payment terminal processes card transactions.

## 10. Vendor discovery checklist

Before selecting a provider/model, obtain written answers and current documentation for:

1. Does the exact terminal model support ECR/POS integration for third-party Django/web POS software?
2. Is integration local (USB/serial/LAN), cloud/API, SDK, or a managed bridge?
3. Which operating systems and browser environments are supported?
4. Is there a documented sandbox/test terminal and test merchant account?
5. How are requests authenticated and responses/callbacks verified?
6. Are transaction status inquiry, cancellation, reversal, refund and duplicate detection supported?
7. What are timeout, retry, offline and late-response rules?
8. What transaction IDs, authorization codes and settlement reports are returned?
9. What certification, security review, merchant onboarding and production approval are required?
10. What are the terminal purchase/lease, transaction, integration, support and maintenance costs?
11. Are there restrictions on using the terminal with third-party POS software or multiple registers?
12. Who provides installation, firmware updates, replacement and technical support?

Record the exact provider contact, document version/date, terminal model and confirmed answers in the implementation issue before coding.

## 11. Estimated effort — preliminary planning only

Initial engineering estimate for one provider/model after receiving a usable integration kit:

| Workstream | Estimate |
|---|---:|
| Provider/terminal discovery and architecture | 2–3 working days |
| Device bridge or provider communication adapter | 3–5 working days |
| POS orchestration, attempt states and checkout integration | 3–5 working days |
| Timeout, duplicate, reconnect and recovery safeguards | 3–4 working days |
| Automated tests, reconciliation and cashier UX verification | 4–7 working days |
| **Indicative total** | **15–24 working days** |

This is not a vendor delivery commitment. It excludes merchant onboarding, hardware procurement, provider certification/UAT, external security review, production rollout and delays caused by incomplete vendor documentation. The estimate must be revised after the exact integration kit and terminal model are reviewed.

## 12. Acceptance criteria

- Cashier selects Card and the POS sends the exact approved amount/currency to the assigned terminal.
- Cashier does not manually re-enter the amount on the terminal or manually mark an unverified transaction paid.
- Approved transaction is correlated to exactly one intended POS payment and sale.
- Declined/cancelled transactions do not satisfy the payment amount.
- Timeout/unknown state is recoverable without blind duplicate charging.
- Duplicate, delayed and out-of-order responses are safely handled.
- Browser refresh, network loss and local bridge restart do not lose server-side payment-attempt history.
- Split payments work with cash, existing digital payment methods and terminal card payments.
- Existing proof requirements for GCash, Maya and bank transfer remain unchanged; card terminal processing must not be incorrectly treated as a proof-upload method.
- Store/branch scope, register assignment, permissions, audit logs, checkout idempotency and stock reservation remain correct.
- Refund/void status is truthful and linked to the original provider transaction.
- Card credentials and sensitive authentication data never enter POS storage or logs.
- POS payment totals reconcile with provider transaction/settlement records.
- Desktop and supported cashier-device workflows are tested with the actual provider terminal.

## 13. Delivery phases

1. **Discovery (not started):** contact candidate providers, obtain current ECR/API documentation, identify exact terminal model and merchant requirements.
2. **Technical proof of concept:** demonstrate one amount request and one authenticated approval/decline response using a provider sandbox or test terminal.
3. **Architecture and data model:** finalize provider adapter contract, terminal configuration, payment attempt lifecycle and recovery strategy.
4. **MVP integration:** support one provider and one confirmed terminal model; implement approved/declined/cancelled/unknown flows.
5. **Hardening:** duplicate protection, callback verification, reconnect/recovery, audit, refunds/voids and reconciliation.
6. **Pilot and release:** merchant/provider UAT, cashier training, deployment monitoring and documented support procedures.
7. **Additional providers:** add BDO, BPI or other adapters only after their integration capabilities are independently confirmed.

## 14. Current status and boundaries

- Current POS payment methods are payment-recording options; external card processing is not integrated.
- The existing Card method must not be described as connected to a bank terminal.
- Maya is the first provider candidate to investigate, not a confirmed selection or integration commitment.
- BDO and BPI are future candidates subject to vendor confirmation.
- No device protocol, SDK, credentials, terminal model or merchant agreement has been selected.
- This feature remains planned until discovery and implementation are separately approved and verified.

## Related documentation

- [Enhancement backlog](../ENHANCEMENT_BACKLOG.md) — ENH-319.
- [Project architecture and development roadmap](PROJECT_ARCHITECTURE_AND_DEVELOPMENT_ROADMAP.md).
- [POS workspace and user guide](POS_WORKSPACE_AND_USER_GUIDE.md).