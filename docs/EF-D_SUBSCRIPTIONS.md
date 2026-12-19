# EF-D business subscriptions and setup

This deployment-only pilot computes prospective tenant entitlements. Existing views, APIs, menus and operator permissions remain unchanged. A ready result does not authorize a person, confirm a terminal lease or certify a sale. Keep existing access controls and restrictions until the central policy and migration comparisons are accepted.

## Rehearsal on an isolated copy

Back up the database, inspect the migration plan and apply migrations. Core 0002 adds plan revisions, a current subscription per business and links for included and suspended modules. It does not enroll businesses. Review and synchronize the [registry](EF-C_REGISTRY.md) first.

Use reviewed IDs from the copy. The example uses business 12, branch 32 and operator 57. Plan names and module selections are examples only.

```shell
python manage.py sync_module_registry
python manage.py sync_module_registry --apply
python manage.py provision_subscription --business 12 --plan example --revision 1 --compatibility --module aes.platform.organization aes.retail.catalog aes.retail.inventory aes.retail.sales aes.retail.pos
```

Review the preview, then repeat the enrollment command with `--apply`. Include all dependencies explicitly. Use compatibility only for an existing business whose intended entitlements have been reviewed. The flag records provenance and grants no exceptions. For a new business omit the flag. No subscription or an unavailable module yields a negative decision. Platform Users cannot be included. Creating a new revision leaves previous subscribers unchanged. The initial enrollment command refuses conflicting revisions and replacement of existing subscriptions.

```shell
python manage.py module_readiness --business 12 --module aes.platform.organization
python manage.py module_readiness --business 12 --module aes.retail.pos --branch 32 --operator 57
python manage.py set_module_availability --business 12 --module aes.retail.catalog --operation suspend --reason "Scheduled maintenance"
```

Suspension and resumption require a reason and preview by default. Append `--apply` to persist. Use `--operation resume` to remove the suspension. Suspending catalog also prevents readiness for dependent POS in that business. Other subscribers retain their plan. Resumption cannot bypass expiry or missing dependencies. Help is protected from suspension. Writes and audit events share a transaction. Audit entries identify the command, so preserve deployment operator logs for attribution.

## Operational boundaries

Terms include the start and exclude the end. The initial command starts immediately with no end date. No billing, automatic renewal, plan replacement, historical subscription ledger or commercial tiers are implemented. Plan module sets are fixed through the provisioning command. Do not edit them through the ORM. Availability also requires synchronized, code-matching definitions. A registry update can require resynchronization.

Organization setup can start without personnel. For POS, select an active branch belonging to the business, an active default warehouse, an active terminal and an operator with that active primary assignment. Business membership, capabilities, resource checks and transaction rules remain separate.

Before enforcement compare current access against proposed results on a protected populated copy. Review every difference and decide downgrade, in-flight transaction and retention policies. Preserve tenant records and audit history. Reversing core 0002 removes subscription data. Restore from a tested backup if rollback is necessary.
