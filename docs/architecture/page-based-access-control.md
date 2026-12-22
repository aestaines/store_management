# Page-based access control

Status: approved design; implementation pending.

## Administration contract

One functional page is one permission. Ordinary CRUD, import and export routes
belong to the page, subject to business validation and record scope. Sensitive
approval, refund, financial, payroll and register-closing workflows require
separate page boundaries. No independent action matrix for business owners.

Job positions inherit no unassigned pages. Personnel inherit position access
with optional explicit allow or deny exceptions. Deny takes precedence.
The same resolver controls navigation and backend routes, including APIs.
Unregistered protected routes fail closed.

## Roles and scope

Platform super administrators administer the platform, not unrestricted tenant
operations. Owners access implemented subscribed pages in owned businesses.
Business administrators receive authorized administration and operational
pages. Users receive position pages and individual exceptions. Validate active
identity, tenant membership, branch scope, subscription, module availability,
setup and record ownership independently of page grants.

## Registry and migration

Trusted deployment manifests define stable page keys, route families, menu
metadata and dependencies. Synchronization must be automatic and idempotent.
Use one position page editor and one optional personnel exception editor.
Move catalog reference settings into Settings with independent page access.

Inventory every route, decorator, menu and object scope before enabling pages.
Introduce additive registry and grants, test a scoped pilot, preview legacy
grant migration, and require explicit review of privilege expansions (for
example read-only products becoming full product management). Do not silently
grant writes. Preserve audit history and existing data. Retire old editors
only after migration and acceptance. Do not use a global Django permission
bypass or namespace-wide route grant.

## Acceptance

Browser tests must exercise administrator removal, owner navigation, page
grant and revocation, individual overrides, normal page operations, direct
URL/API denial, inactive accounts, suspended modules, cross-tenant and
cross-branch object access. Test each module before rollout. Pause unrelated
module development until authorization foundation is accepted.

## Confirmed design principle: simple grants, protected workflows

The owner confirmed that the permission editor must not expose separate edit,
delete or other CRUD action checkboxes. Ordinary operations belong to their
functional page; sensitive or complicated administrative operations must be
separated into independently authorized pages where appropriate.

Before activating any page, review its data mutations, lifecycle transitions,
record scope, cost/confidential data exposure, deletion constraints and approval
requirements. Page access alone does not override these invariants.

For workflows requiring manager or supervisor approval, use separate approval
pages and enforce maker-checker separation where required. Submitted records
must not be silently modified; rejection, correction, reversal and resubmission
must follow explicit state transitions with audit evidence. A job title alone
does not confer approval authority. Preserve existing stronger safeguards until
a replacement is verified. Examples for future analysis include purchase
approval, refunds, stock count approval, attendance corrections, leave approval,
and payroll approval/release; these examples are not claims of implementation
or blanket requirements for every business.

Keep tenant, branch, subscription, readiness, object-level access and
referential integrity checks independent of page grants. Never permit a page
grant to bypass protected record deletion, approval or ownership rules.
