# Store Management expenses

An expense belongs to a branch. An expense category belongs to a business and is shared by its branches. The selected workspace determines both. A user needs an active branch, plan coverage, page access and the View action on each page they open.

## Local rollout

Back up MariaDB first and stop application writes during migration. The split is forward-only. Restoring the backup is the rollback path for the data migration.

1. Run `python manage.py migrate --plan` and `python manage.py migrate`.
2. Enable `ERP_BUSINESS_WORKSPACE_ENABLED=true` and `ERP_STORE_EXPENSES_ENABLED=true` in the local development environment.
3. With the Expenses module registered, run the following from the project root. Use your business code in place of MART.

```powershell
python manage.py sync_page_registry --apply
python manage.py sync_operational_capabilities --apply
python manage.py prepare_store_expenses
python manage.py prepare_store_expenses --apply
python manage.py seed_expense_categories --business MART
```

The preparation command covers two pages and eight actions. It requires local development or test MySQL with DEBUG enabled for writes. If it reports retained grants, review those assignments before activation. The commands do not assign personnel access. Restart the application after changing settings.

## Existing records

The migration copies used definitions to the businesses identified through their expenses and repoints the category foreign keys. It preserves amounts, dates, stores, receipt paths and active flags. Existing standard definitions are copied to all current businesses. Original definitions remain unassigned for legacy data. Review unused custom labels manually since they have no reliable owner. Seed new businesses explicitly. Without a business code the seed command targets legacy definitions only.

## Acceptance checks

- Grant Expenses and View branch expenses. Verify the selected branch list appears and create, edit, receipt and delete actions remain unavailable.
- Grant the four additional record actions individually. Verify a form opened before switching branch cannot save afterwards.
- Grant Expense categories and View expense categories independently. Add category creation and editing only for designated staff. Editing includes status changes. Used categories cannot be deactivated.
- Use the same category name in MART and BOTIKA. Rename one and verify the other remains unchanged. Check that another branch of MART sees the renamed category.
- Remove page access and confirm both the link and direct requests are blocked. Repeat after plan suspension.
- Verify receipt files cannot be served directly by the deployment's media server. The Django receipt view checks permissions. Existing file storage paths are unchanged.
