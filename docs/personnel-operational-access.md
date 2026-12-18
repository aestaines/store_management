# Personnel operational access cutover

Activated personnel currently have restricted login. Configured role defaults and overrides do not grant global Django permissions. This explains why staff see profile functions but not operational menus.

The explicit personnel authorization foundation validates account lifecycle, single active tenant membership, absence of global privileges, active primary branch and absence of foreign assignments, then checks the configured permission and requested branch.

Do not add operational routes to the middleware allowlist until each route's object queries, forms, writes, APIs, reports and exports are verified for tenant and branch isolation. Menu visibility must use the same authorization policy as the backend.

Acceptance gates:
- Fresh database with manually created businesses and staff, no seed dependency.
- Each of the five staff roles: default permissions, allow/deny overrides and role changes.
- Direct URL and API access match menu access.
- Foreign tenant, unassigned branch, inactive account and revoked assignment denied.
- No global group or user permission grants for restricted personnel.
- Enable modules incrementally only after regression tests pass.

This foundation does not enable operational menus. Catalog, financial and other unverified module routes remain restricted.
