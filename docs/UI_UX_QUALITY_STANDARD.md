# AESBizNiz UI/UX quality assurance and design standard

## Governance
Evaluate suggestions against user benefit, workflow clarity, accessibility, consistency, security, performance, implementation and maintenance cost. Fix objective defects proactively; defer low-value complexity, document meaningful future enhancements, and consult the product owner on material workflow or architectural changes. Product owner can pause and request review. Never treat an aesthetic preference as an automatic requirement.

## Design system baseline
Use existing Bootstrap components and shared templates. Consistent page headings and primary actions; compact responsive filters and tables; labels and required markers; accessible validation, keyboard focus and confirmation dialogs; consistent status colors with text; helpful empty/loading states; no horizontal page overflow (contained table scrolling is acceptable); readable mobile layouts. Preserve business and security rules. Review desktop 1440x900, tablet 768x1024, mobile 390x844.

## Evidence and gates
Phase 1 captures synthetic-data screenshots and JSON diagnostics for login, dashboard and platform users at three viewports. Diagnostics include document overflow, loaded broken images and potentially unlabeled controls. These are advisory heuristics, not full accessibility audits. CI uploads evidence even on failure, retained seven days. Functional assertions remain blocking. Review evidence before setting baseline-specific blocking thresholds; do not approve unexpected regressions automatically. No real customer screenshots or credentials in artifacts.

Phase 2: expand personnel and operational scenarios, add axe-core with pinned dependency and review violations, establish approved screenshot baselines with stable environment, introduce Lighthouse for representative pages. Phase 3: AI-assisted review of screenshots and actionable recommendations; no paid API or unattended external upload without approval. Human review remains necessary for aesthetics and business usability. Do not claim zero defects or WCAG compliance from automated checks.

Local watcher currently preserves terminal logs only; temporary screenshots are cleaned with its clone. GitHub artifacts provide persistent review evidence. Windows visual acceptance and artifact review remain separate from Linux CI.
