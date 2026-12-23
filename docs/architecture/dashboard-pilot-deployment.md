# Dashboard PBAC pilot deployment

Scope: dashboard.home only. Other operational routes retain legacy authorization.
Do not enable in production before local acceptance. Back up the database and
record the current Git revision and environment settings before deployment.

## Stage 1: Install with pilot disabled

After the reviewed PR is merged, pull master. Keep
PAGE_DASHBOARD_PILOT_ENABLED=false in the environment. In the project virtual
environment run:

```powershell
python manage.py migrate --plan
python manage.py migrate
python manage.py check
python manage.py sync_module_registry --menus --pages
python manage.py sync_module_registry --menus --pages --apply
python manage.py sync_module_registry --menus --pages
python manage.py activate_page_pilot
python manage.py activate_page_pilot --apply
```

Review previews before applying. Stop on errors or unexpected registry changes.
The repeat sync should show no changes. Activation requires an enabled Dashboard
module and exact reviewed route mapping. Activation does not assign grants.
New non-pilot pages remain inactive. Do not bulk activate them.

## Stage 2: Prepare local tenant

Use an active business, active branch and active subscription containing Dashboard.
As primary owner, select the branch and use the Page Access Preview editor for an
active job position to grant Dashboard. Assign the position to an active user
with valid branch access. Administrator grants and personnel exceptions are
separate owner-managed editors. Do not automatically translate legacy grants.

## Stage 3: Enable locally

Set PAGE_DASHBOARD_PILOT_ENABLED=true in the environment used by Django and
restart the server. In PowerShell for the current process and its children:

```powershell
$env:PAGE_DASHBOARD_PILOT_ENABLED="true"
python manage.py runserver
```

## Acceptance checklist

- Platform dashboard unchanged.
- Owner with selected entitled branch sees Dashboard.
- Administrator without grant denied; grant permits; revocation denies.
- Personnel position grant permits; deny override blocks; inherit restores.
- Direct Dashboard URL and sidebar agree; revoked access takes effect on next request.
- Login and workspace switching land on permitted destinations.
- Foreign/inactive branch and suspended/expired subscription deny access.
- Minimal Dashboard shows selected branch, not operational totals or valuation.
- Unrelated legacy navigation and operational permissions remain intact.
- Check desktop/mobile and light/dark themes.
- Test disabling the pilot and verify legacy Dashboard returns.

## Rollback

Stop the server, set PAGE_DASHBOARD_PILOT_ENABLED=false, and restart.
Do not delete page grants, reverse migrations or reset the database for ordinary
pilot rollback. The additive registry and audit history are retained. Legacy
authorization resumes for Dashboard; PBAC grants are not translated into legacy
permissions. Investigate failures before re-enabling. Database restoration is a
separate recovery operation requiring explicit review.

## Limits

This is not full ERP PBAC rollout. Other pages require individual route, object
scope and sensitive workflow review. Local browser acceptance is still required.
