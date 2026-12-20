# RBAC-02 — Module-grouped role management

Issue #103. Proposed design; not an assertion of live enforcement.

![Desktop and mobile role editor wireframe](role-permissions-wireframe.svg)

## Foundation audit
- `apps/core/functional_roles.py`: owner-only proposals; reviewed action allowlist currently limited to POS open/hold/resume, catalog/inventory view and sales view. Preview is explicitly not live authorization.
- `apps/core/registry.py`: validates manifest actions, legacy mappings, delegates, routes and dependencies.
- `apps/organization/templates/organization/role_planner.html`: flat action checkboxes; position recommendations do not grant access.
- Preserve existing authorization until endpoint-by-endpoint mapping, deny precedence and cross-tenant tests pass. Do not automatically grant newly registered actions.

## Proposed UI
Search module/action; expandable module cards with selected/eligible counts; native checkbox inputs styled as accessible switches; module-level select/clear affects eligible actions only. Show unavailable modules with reason. Templates are explicit starting points, not grants. Review changes before saving; show affected personnel and branches. Mobile stacks cards and actions, no horizontal scrolling. Use existing theme tokens and keyboard focus. Show empty, loading, validation, stale revision and permission-denied states.

## Security and rollout
Subscription, active business membership, branch assignment, explicit capability and record scope are separate gates. Platform administrator cannot read private tenant data. Existing owner-only role mutation remains until delegated administrator authority is explicitly reviewed. Register actions incrementally with module delivery; unimplemented actions cannot be granted. Audit role changes, preserve explicit denies and test direct URLs/POSTs, revocation, concurrency, and tenant isolation. Distinguish recommendations from live grants in all screens.

## Acceptance
Verify desktop/mobile, all themes, keyboard operation, selection counts, filtering without lost selections, unavailable actions, tampered POSTs, review and audit, no implicit grant. Capture actual screenshots after implementation; manual acceptance pending.

## Implementation checkpoint · RBAC-03

The [wireframe](role-permissions-wireframe.svg) covers two entry points with different effects.

| Entry point | Scope | Review before saving |
| --- | --- | --- |
| Roles & permissions → Edit | Platform superuser, existing global groups | Added and removed permissions plus the number of users in the group. Store Owner user management stays required. |
| Job position → Role planner → Create a role | Business owner, eligible reviewed actions | Selected actions for the new recommendation. No personnel or branch grants. |

Search matches a module or action. Collapsing or filtering preserves checked values. Counts include hidden selections. Bulk buttons disappear when a filter hides any rows in the module. Reset restores saved permissions in the live editor or the initially rendered choices in the planner. Space toggles a focused switch. Escape closes review without submitting. With JavaScript disabled the native form submits directly and server validation still applies.

The global editor retains its existing save and audit rules. It has no branch breakdown or concurrent-edit protection. Signed revisions remain specific to position recommendations. Validate all palettes and dark mode on the complete pages during acceptance. Keep future module actions out of defaults until reviewed.
