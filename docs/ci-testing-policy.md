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
