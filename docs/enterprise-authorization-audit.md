# EF-A.1 legacy authorization dependency audit

Reviewed source at f31e41877355d31891bc7011a37b524efeb7735b. This is a targeted accounts audit, not an exhaustive operational route audit.

| Source under apps/accounts | Observed dependency | Transition requirement |
|---|---|---|
| models.py | Staff membership fixed role choices and biz_staff_valid_role constraint | Preserve until compatible migration; employment independent of grants |
| staff_onboarding.py | Validates role and records it on creation | Introduce role-independent provisioning at controlled cutover |
| personnel_forms.py | Create role required, edit role optional | Revise forms and validation together |
| personnel_import.py | Role column in import schema | Version templates and preserve correction workflow |
| personnel_import_service.py | Role validated against model choices | Support role-independent import without implicit grants |
| staff_readiness.py | Permitted staff role is an activation condition | Separate identity readiness from operational authorization |
| staff_permissions.py | Configured permissions from ROLE_PERMISSIONS and overrides; optimistic configuration version | Preserve explicit denies and delegation boundaries; compare effective access |
| roles.py | Django groups and module-level permissions | Inventory legacy consumers before replacing |
| personnel_operational_access.py | Explicit permission guard uses configured permissions | Replace with scoped authorization only after parity review |
| personnel_middleware.py | Restricted identity checks and fail-closed membership validation | Keep restrictions until tested operational cutover |
| store_access.py | Separate store scope and primary store helpers | Preserve POS primary-store rule and integrate scoped grants |
| models.py BusinessPermissionGrant | Delegated governance grants | Keep governance separate from operational roles |

## Sequence and gates

1. Retain current schema and security behavior during EF-B. Organization assignments must not grant access or depend on a particular staff role.
2. Build registry and tenant role assignments in EF-C through EF-F. Support owners/admins without duplicate employment records.
3. Inventory remaining views, decorators, templates, imports, exports, APIs, services and tests; map each legacy action and scope. Do not assume module-level grants are equivalent to granular permissions.
4. Prepare reversible mapping and report ambiguous or unmapped grants. No automatic escalation, no unrestricted union of legacy and new permissions. Preserve explicit denies until reviewed.
5. Switch registration, import and activation readiness together with tested compatibility. Validate fresh and populated databases, cross-tenant access, restricted accounts, delegated grants and POS branch rules.
6. Retire legacy fields and constraints only after cutover acceptance and backup/recovery review.

No schema or runtime change is introduced by this audit. Operational consumers and migration mapping remain incomplete. PR 79 local MariaDB and manual UI acceptance remain pending.
