# SUB-01 — Subscription presentation

Proposed design for issue #100. See [UI/UX baseline](../UI_UX_DESIGN_BASELINE.md).

![Four subscription screen wireframes](subscription-wireframes.svg)

## Design decisions
Keep code and revision stable for existing subscriptions. Separate presentation editing from protected price/module changes. Reuse public visibility; enforce existing publication eligibility. Display name and description are plain text. Backfill readable names; preserve IDs and payment history. Public cards show actual configured terms and modules, not illustrative prices. Review presentation changes with audit logging and platform-only authorization.

## Responsive behavior
Desktop: plan list with action column, two-column form where space permits, pricing cards in a responsive grid. Mobile: stacked fields, full-width actions, one pricing card per row, no horizontal page overflow. Use shared theme tokens, visible focus, accessible labels and validation messages.

## Acceptance
Verify existing plans, used-plan presentation editing without changing terms, public registration selection, visibility, ordering, escaped text, permission denial, mobile and theme behavior. Actual screenshots and owner acceptance remain pending implementation.
