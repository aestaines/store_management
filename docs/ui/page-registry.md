# UI page evidence registry — initial audit

Source: browser_tests/smoke.py at 5e481c1f51d912d69313564153fade77626c5c81. Existing capture_ui produces PNG and JSON diagnostics at 1440, 768 and 390 pixel widths. Entries below are observed capture names, not approved designs. Route names refer to Django reverse names where verified. Acceptance and specifications remain pending.

| Evidence name | Page / route | Status |
|---|---|---|
| login | accounts:login | Existing capture |
| dashboard | dashboard:index | Existing capture |
| platform-users | accounts:user_list | Existing capture |
| business-users | accounts:business_user_list | Existing capture |
| invite-administrator | Administrator invitation via directory | Existing capture |
| personnel-branches-pending | accounts:personnel_branches | Existing capture |
| personnel-branches-ready | accounts:personnel_branches | Existing capture |
| organization management | Organization reference module | Planned |

For each page specification record purpose, route, actor and scope, actions, field validation, states, desktop/tablet/mobile behavior, accessibility, evidence identifier, tested commit and acceptance date. Keep actual screenshots in controlled CI artifacts until reviewed for safe documentation publication. This initial inventory is deliberately partial; expand from all capture calls and URL/template audit.
