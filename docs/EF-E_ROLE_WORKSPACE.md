# Roles and capabilities preview

Open Organization Management, select an active business you own, then select **Roles & capabilities**. The same screen opens from **Recommend roles** on an active job position. Platform administrators and delegated administrators do not receive this owner-only editor.

## Before review

Use a protected test copy with the four core migrations applied. Follow [the subscription rehearsal](EF-D_SUBSCRIPTIONS.md) to synchronize the registry and explicitly enroll the test business. Full template coverage uses catalog, inventory, sales and POS. An empty registry or missing subscription disables creation and displays setup guidance. No enrollment occurs on page load.

## Owner acceptance

1. Choose Cashier. Check that Open POS, Hold sale and Resume sale are selected. Change the name and save. Open the saved role and verify its actions.
2. Create Stock Viewer and Sales Viewer. Choose individual actions across modules and save a custom role. Verify that changing one role leaves the starter template intact.
3. Choose a job position. Select two roles and save. Verify that the recommendations persist. Clear the selections and confirm removal. Personnel assignments and live access must remain unchanged.
4. Edit a role in two tabs. After saving the first, submit the second. Reload when warned of a stale form. Verify the first edit survives.
5. Compare desktop, tablet and phone layouts, keyboard focus and light/dark palettes. Verify a different business owner cannot access the editor using a copied link.

Only the six reviewed actions across four modules are editable. Saving a shared role updates its proposed actions for all its preview assignments. A suspended action blocks edits on an affected role until reviewed. This screen does not assign staff, modify groups or enforce permissions. See [functional role boundaries](EF-E_FUNCTIONAL_ROLES.md).

## Verification

Run python manage.py test apps.core.tests.test_role_workspace. The isolated browser rehearsal used synthetic records, the project base template, Bootstrap, local styles and mocked unrelated views and navigation context. It exercised creation and recommendation confirmation at phone width and checked for page overflow at 1440, 768 and 390 pixels in both display modes. Verify the full sidebar and icons during integrated acceptance.
