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
