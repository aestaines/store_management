# Capability actions

Migration `core.0019_capability_action` creates the empty `core_capabilityaction` table. It leaves menu items, resources, job positions, subscriptions and authorization unchanged. The existing module and menu sync command does not insert action rows.

## Dictionary rules

Each row describes a reusable operation. A later resource mapping will specify which operations a resource supports. A separate grant will specify who can use a supported operation within the current business and branch.

| Field | Meaning |
|---|---|
| code | Unique across modules, including inactive rows. Use up to 80 lowercase ASCII letters, digits or underscores, beginning with a letter. |
| name | User-facing label. Editing the label preserves the code. |
| description | Explain the operation and its intended scope. |
| sort_order | Lower values appear first. Code resolves ties. |
| is_active | Dictionary status for future registration. It has no effect on current permissions. |

Use model save for writes. It validates identifiers and prevents changing a registered code. Bulk writes and direct updates bypass model validation. The database enforces unique and nonempty codes. Retire an action by deactivating it and preserve its identity.

## Proposed vocabulary for later registration

| Group | Action codes |
|---|---|
| Read and maintain | view, view_detail, create, update, delete, archive, restore |
| Exchange documents | import, export, print, upload, download |
| Decisions and processing | submit, approve, reject, cancel, receive, post, reverse |
| Administration and exceptions | assign, configure, override |
| Product fields | view_cost, manage_price |

Use `update` for both the Edit control and saving an edit. For Products, viewing the list, exporting rows and reading cost are independent decisions. Export should include cost only when both export and cost access are authorized. Existing manifest actions such as `pricing` and broad `manage` permissions require explicit review before mapping. Never infer new grants from matching labels.

## Verification

Run `python manage.py migrate`, then `python manage.py test apps.core.test_capability_action apps.core.tests.test_populated_upgrade`. Reversing 0019 drops the dictionary table and any stored actions. Test reversal only on disposable data.
