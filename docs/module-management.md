# Module Management

After pulling the release, run `python manage.py migrate`. Migration core.0016 starts with the administrator switch enabled and the default sidebar group for existing rows. Deployment availability, plan contents and personnel grants are preserved.

## Add a module

1. Implement its Django routes, authorization, tenant and branch filters, and tests. Add its trusted plugin definition in `apps/core/module_manifests.py` with a unique key and entry route, actions, dependencies, and setup requirements. Include the authorized entry link in `apps/core/navigation.py`. Map any additional namespaces or shared routes in `apps/core/module_navigation.py`.
2. Connect staff actions to their scoped handlers and register them in `apps/accounts/position_actions.py`. A display label or permission reference alone grants no access.
3. Deploy the code and migrations. Sign in as Super Administrator and open **Module Management**. Review the pending deployment changes and select **Synchronize registry**. The command-line equivalent is `python manage.py sync_module_registry` for a preview, then `python manage.py sync_module_registry --apply` for deployment operators. The web review blocks retiring a module referenced by a plan.
4. Check **Configure** for dependencies, position controls, and setup requirements. **Ready** means the module can be included in a plan. Each business must still meet its branch and operator requirements.
5. Open **New plan** and select the module. Required dependencies are included at review. Publish a new revision for a plan already in use. Assign that revision to the intended businesses separately. Existing enrollments are unchanged.
6. Have the business owner review position permissions. Check that an authorized employee can use the action and a different employee cannot reach it by direct URL.

## Operate the registry

The administrator switch controls retail modules across the installation. Disabling blocks the module's retail routes, removes its sidebar entries and excludes it from the plan catalog. Platform services are protected. Existing plan references, including historical revisions, and enabled dependent modules block shutdown. Use the business subscription page to suspend a module for a single business instead.

Sidebar labels, groups and order apply to authorized links. Choose an existing group name or enter a new section. Lower numbers come first. Clear the group and label and set the order to zero to restore the default presentation. A reason is required for each audited change. Synchronization preserves administrator settings.
