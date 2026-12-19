# AESBizNiz reusable UI component inventory

Source reviewed at 1346bcdfc433e1093bcd86e67d4ce7680d43a57e. Preserve existing Bootstrap and appearance behavior. This is a baseline inventory, not visual acceptance.

| Existing source | Reuse / improvement |
|---|---|
| templates/base.html | Shared shell; future workspace and business context navigation in EF-G |
| static/css/app.css | Existing brand, workspace and Bootstrap semantic tokens; consolidate duplicate defaults only after visual checks |
| templates/generic_list.html | Listing heading, toolbar, filters, table and actions; standardize in reference module |
| templates/form_page.html | Existing form shell, CSRF and warnings; preserve workflow-specific content |
| templates/partials/_form_fields.html | Labels, help and errors; review programmatic error association and checkbox group semantics |
| templates/partials/_pagination.html | Compact page size and query preservation; verify repeated filter values |
| templates/partials/_confirm_modal.html | Shared confirmation; associate dialog title and description |
| templates/partials/_status_badge.html | Text status with semantic colors; review domain-specific states |
| templates/partials/_empty.html | Shared empty state; add contextual next action where authorized |
| templates/accounts/includes/user_selector.html | Search, results and load more; review reusable single/multiple selection with unique IDs |

## Reference page patterns

Use existing semantic theme variables rather than hard-coded white surfaces. Keep page heading, contextual description and primary action together; secondary actions remain distinct. Lists use compact filters, contained table scrolling, meaningful empty state, pagination and accessible row actions. Forms group related fields, retain CSRF, expose field errors and preserve entered values. Dialogs identify purpose and consequence, provide cancel and keyboard focus. Status must be readable without color. Organization reference pages must preserve tenant authorization and history; position assignment does not grant permissions.

## Increment

Shared confirmation dialog now has explicit accessible title and description associations. No visual redesign or behavioral change intended. Browser and accessibility verification pending. Do not claim WCAG conformance. Next: inspect organization templates, establish reference layout and extend browser evidence; introduce pinned accessibility tooling separately.
