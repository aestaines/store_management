# CI Testing Policy

## Development feedback and merge gates

- Documentation-only changes (Markdown files and files under `docs/`) skip Django and browser tests on pull requests and master pushes when the changed-file range is known and nonempty.
- Draft pull requests may use targeted browser checks for recognized UI-only changes or module tests for recognized test-only changes. Accounts test-only changes are included unless a security-sensitive path matches the full-test rules.
- Authentication, permissions, tenant boundaries, migrations, settings, security, application logic, dependencies, workflows and unknown paths continue to require full tests.
- Non-draft application pull requests require the full MySQL 8 suite and browser smoke tests. Draft feedback is not a merge gate.
- Application changes pushed to master, nightly runs (02:00 Manila), and manual runs retain full regression testing. Unknown or empty diffs fail closed to full testing.
- Superseded runs are cancelled. Batch related changes into one commit when practical.
- Further dependency-aware application-code selection and parallel testing require measured validation before rollout.

Baseline: PR #68 run 50227687144 took 3m 33s overall; MySQL job 2m 54s, test execution 2m 03s. These are observed timings, not guaranteed targets.

## Batch-based accelerated development (approved December 2026)

- Freeze each batch's requirements and acceptance criteria; implement related code, migrations, tests and documentation together in one branch and consolidated PR where practical.
- Use targeted local automated tests during development and a consolidated manual UI checkpoint before final integration. Provide exact commands, migration requirements, known limitations and acceptance criteria.
- Consolidate defect fixes; resolve critical and functional blockers before closing the batch. Defer nonblocking enhancements to the backlog.
- Retain full integration CI for final application PRs and security-sensitive changes, migration checks, tenant isolation checks and post-merge verification. Do not weaken authorization or data integrity for speed.
- Routine engineering decisions do not require repeated approval; escalate material business, security, architecture and destructive decisions.
- Update relevant Jira records, documentation and FAQ at the checkpoint. Proceed to the next batch after acceptance and final quality gate.

This policy describes the delivery process; it does not itself change workflow triggers or certify production readiness.

## Enterprise Foundation test lifecycle (19 December 2026)

Distinguish obsolete assertions from temporarily unrelated regression tests. Retire or rewrite an assertion only when its underlying behavior has actually been superseded and replacement coverage exists; document the requirement, replacement and affected tests. Do not skip failing tests simply to pass CI. Fixed-role seeding and global-role compatibility tests remain applicable until operational cutover. Restricted personnel, tenant isolation and account lifecycle tests remain mandatory. Navigation assertions will be revised at EF-G with equivalent access coverage.

For local EF-B iteration use `python manage.py test apps.organization apps.accounts apps.core --verbosity 1` plus `python manage.py check` and `python manage.py makemigrations --check --dry-run`. Operational suites may be omitted from these targeted local runs, not deleted. The existing CI workflow intentionally retains full MySQL and browser checks for application logic, settings, migrations and security changes, including draft PR 79. A future dependency-aware draft tier requires measured validation and a separate workflow review; full final PR, nightly and master regression gates remain unchanged. No tests have been identified for immediate deletion in the inspected role, restricted personnel and navigation files.

### Conservative draft selection pilot

Organization test-only changes are now eligible for the existing draft module tier, with organization, accounts, core and stores tests together and the existing browser smoke check. Security-sensitive paths still force full CI. Any organization application code, migration, settings or workflow change forces full CI; mixed or unknown paths fail closed. This deliberately narrow pilot does not yet accelerate EF-B PR 79, whose cumulative diff includes schema and settings changes. Measure a qualifying test-only draft before expanding selection. Final non-draft, master, nightly and manual checks remain full for application changes.

Approved test maintenance: use method-level unittest.skip with explicit ENH-322 phase and reason only when a requirement has actually been superseded and its replacement is pending. Track and remove the skip at the replacement checkpoint; retain unaffected assertions in the same file. No existing test is skipped by EF-B. Never defer a genuine security or integrity regression.
