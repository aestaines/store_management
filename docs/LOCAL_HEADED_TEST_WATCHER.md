# Local headed test watcher

Windows PowerShell, interactive desktop, Git access to the repository, and the existing activated Python virtual environment with requirements and Playwright Chromium installed are required.

From the development checkout after merging this change:

```powershell
.\scripts\watch-tests.ps1
```

The watcher clones only the trusted repository's master branch into a unique temporary directory. It runs the current master once, then polls every 30 seconds and runs the headed smoke suite on new non-documentation revisions. It does not run draft PRs, mirror live remote browser sessions, or wait for post-merge CI. Multiple commits between polls may be combined. It never pulls into your development checkout or copies its .env. Tests use SQLite and synthetic data. The existing virtual environment is reused; dependencies are not installed automatically. Logs are under $env:LOCALAPPDATA\AESBizNiz\headed-test-logs. Stop with Ctrl+C; restart to retry a failed revision. Keep one watcher running at a time. If dependencies change, stop and review/install them manually before restarting.

Only run this watcher if you trust code merged to master: a local test process has your Windows user's privileges and is not a security sandbox. Do not run as Administrator. No self-hosted runner or inbound network access is needed. Windows execution must be verified locally; Linux CI is not proof of PowerShell desktop behavior.
