# AESBizNiz UI/UX quality assurance and design standard

## Governance
Evaluate suggestions against user benefit, workflow clarity, accessibility, consistency, security, performance, implementation and maintenance cost. Fix objective defects proactively; defer low-value complexity, document meaningful future enhancements, and consult the product owner on material workflow or architectural changes. Product owner can pause and request review. Never treat an aesthetic preference as an automatic requirement.

## Design system baseline
Use existing Bootstrap components and shared templates. Consistent page headings and primary actions; compact responsive filters and tables; labels and required markers; accessible validation, keyboard focus and confirmation dialogs; consistent status colors with text; helpful empty/loading states; no horizontal page overflow (contained table scrolling is acceptable); readable mobile layouts. Preserve business and security rules. Review desktop 1440x900, tablet 768x1024, mobile 390x844.

## Evidence and gates
Phase 1 captures synthetic-data screenshots and JSON diagnostics for login, dashboard and platform users at three viewports. Diagnostics include document overflow, loaded broken images and potentially unlabeled controls. These are advisory heuristics, not full accessibility audits. CI uploads evidence even on failure, retained seven days. Functional assertions remain blocking. Review evidence before setting baseline-specific blocking thresholds; do not approve unexpected regressions automatically. No real customer screenshots or credentials in artifacts.

Phase 2: expand personnel and operational scenarios, add axe-core with pinned dependency and review violations, establish approved screenshot baselines with stable environment, introduce Lighthouse for representative pages. Phase 3: AI-assisted review of screenshots and actionable recommendations; no paid API or unattended external upload without approval. Human review remains necessary for aesthetics and business usability. Do not claim zero defects or WCAG compliance from automated checks.

Local watcher currently preserves terminal logs only; temporary screenshots are cleaned with its clone. GitHub artifacts provide persistent review evidence. Windows visual acceptance and artifact review remain separate from Linux CI.


## Approved AI-assisted delivery and documentation (19 December 2026)

Use the existing Django/Bootstrap frontend and appearance palettes. Design assistance is a development workstream, not a deployed autonomous external agent. No paid service, external data upload or new account is required for the initial workflow. Generate design specifications from requirements, workflows, permission boundaries and existing components; implement reusable patterns, run browser checks, capture synthetic-data evidence and request consolidated product-owner acceptance. Routine implementation does not require intermediate approval. Material workflow/security decisions require review.

Organization Management is the first reference module. Audit shared shell, forms, tables, filters, pagination, selectors, dialogs, status badges, empty/loading states and theme tokens before introducing alternatives. Preserve CSRF, server authorization and tenant isolation. Design compact desktop layouts and responsive tablet/mobile alternatives, keyboard interaction, focus, accessible labels and text status indicators. POS remains a specialized operational workspace.

Maintain the existing architecture roadmap and consolidated user guide as primary references, with supporting UI specifications and screenshot evidence. Each significant page records route, purpose, authorized actions, fields, workflow, validation, responsive behavior, evidence and acceptance status. Screenshots use synthetic fixtures only. CI evidence is not an approved visual baseline; approve baseline changes explicitly and never auto-accept regressions. Keep accessibility heuristics advisory until reviewed; introduce pinned axe-core and deterministic screenshot comparisons in separate tested increments. Preserve tiered CI and full merge gates.

Definition of done includes functional and security regression, design consistency, responsive and accessibility review, UI specification, screenshot evidence, FAQ/user guide update and product-owner acceptance. The GO SIGNAL includes exact local commands, affected pages and consolidated checks. No external design integration or new visual regression gate is implemented by this document.

## Shared workspace and Personnel Assignments
The active sidebar item uses the table header palette. The soft sidebar background, white top bar, tinted controls and workspace follow the chosen light palette. Dark mode retains neutral surfaces. Status colors represent lifecycle states. POS is highlighted only while active.

Search menu matches authorized labels or group names. Clear the search to restore expanded groups. Open groups are remembered per account on the device. Navigation expands the current section. In compact desktop mode select a group icon to expand it. On phones, Escape clears search first and then closes the menu. The overlay and close button also dismiss it.

On /organization/<business>/personnel/ search by name or employee ID, clear the filter, page through results and open Appointments. Mobile rows combine identity and employee ID. Review workspace-menu and personnel-directory captures alongside the bulk picker. Visual acceptance pending.
