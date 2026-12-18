# Bulk personnel onboarding

Personnel > Import personnel: select one authorized business, download the CSV template, fill the required columns, and upload CSV or XLSX (500 rows, 2 MB). Use internal store codes separated by semicolons, one primary code from that list, and text cells for identifiers with leading zeros. Preview does not create accounts. Confirm valid rows only; validation repeats at confirmation. Existing identities are never overwritten. Accounts remain pending.

Import history records actor, business, filename and counts. Rejected rows can be downloaded as CSV or XLSX for seven days. Correct values and reupload; diagnostic columns are ignored. Run python manage.py purge_personnel_import_corrections daily in deployment to physically remove expired correction data; scheduling is not yet configured.

Personnel > Bulk invitations: select business and up to 25 pending accounts, confirm Send or Renew. Existing secure invitation readiness checks, 24-hour expiration and one-minute cooldown apply. Delivery is synchronous. Review per-person results; no automatic activation.

Operational menus remain restricted until module-specific tenant authorization is verified.
