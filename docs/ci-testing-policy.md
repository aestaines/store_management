# CI Testing Policy

The GitHub Actions workflow applies these rules:

- Documentation-only changes (Markdown files and files under `docs/`) may skip Django automated tests.
- Changes to application code, migrations, dependencies, configuration, or workflow files run Django checks, migration checks, and the automated test suite.
- Mixed documentation and application changes run the full checks and tests.
- Manual workflow runs always run the full checks and tests.
- If the workflow cannot safely determine the changed files, it runs the full checks and tests.

This keeps documentation updates efficient while preserving test coverage for changes that can affect application behavior.
