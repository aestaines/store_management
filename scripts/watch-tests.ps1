# Run interactively from the trusted development checkout. Ctrl+C stops polling.
[CmdletBinding()]
param([ValidateRange(15,3600)][int]$IntervalSeconds = 30)
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (-not $env:VIRTUAL_ENV) { throw "Activate the project virtual environment before starting the watcher." }
$python = Join-Path $env:VIRTUAL_ENV "Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw "Virtual environment Python executable not found: $python" }
$python = (Resolve-Path -LiteralPath $python).Path
$remote = "https://github.com/aestaines/store_management.git"
$root = Join-Path ([System.IO.Path]::GetTempPath()) ("aesbizniz-watch-" + [guid]::NewGuid().ToString("N"))
$logs = Join-Path $env:LOCALAPPDATA "AESBizNiz\headed-test-logs"
New-Item -ItemType Directory -Force -Path $logs | Out-Null
function Invoke-GitChecked {
    & git @args
    if ($LASTEXITCODE -ne 0) { throw "Git failed ($LASTEXITCODE)." }
}
$last = $null
try {
    Invoke-GitChecked clone --no-checkout --single-branch --branch master $remote $root
    Write-Host "Watching trusted master every $IntervalSeconds seconds. Ctrl+C to stop."
    Write-Host "Python: $python | Logs: $logs"
    while ($true) {
        try {
            Invoke-GitChecked -C $root fetch --no-tags origin master
            $sha = (Invoke-GitChecked -C $root rev-parse FETCH_HEAD).Trim()
            if ($sha -notmatch '^[0-9a-f]{40}$') { throw "Unexpected revision." }
            if ($sha -ne $last) {
                if ($last) {
                    & git -C $root merge-base --is-ancestor $last $sha
                    if ($LASTEXITCODE -ne 0) { throw "Master history changed; stop and review before restarting." }
                    $changed = @(Invoke-GitChecked -C $root diff --name-only $last $sha)
                } else { $changed = @("initial-run") }
                $last = $sha
                if (@($changed | Where-Object { $_ -notmatch '(^docs/|\.md$)' }).Count -eq 0) {
                    Write-Host "Skipping documentation-only revision $sha"
                } else {
                    Invoke-GitChecked -C $root checkout --detach --force $sha
                    $log = Join-Path $logs ("{0}-{1}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"), $sha.Substring(0,12))
                    Write-Host "Running headed tests for $sha"
                    Push-Location $root
                    $names = @("DB_ENGINE","DJANGO_DEBUG","USE_HTTPS","DJANGO_SECRET_KEY","BROWSER_HEADED","BROWSER_SLOW_MS","PYTHONUNBUFFERED")
                    $previous = @{}
                    foreach ($name in $names) { $previous[$name] = [Environment]::GetEnvironmentVariable($name,"Process") }
                    try {
                        $env:DB_ENGINE = "sqlite"
                        $env:DJANGO_DEBUG = "True"
                        $env:USE_HTTPS = "False"
                        $env:DJANGO_SECRET_KEY = "local-watcher-test-only"
                        $env:BROWSER_HEADED = "1"
                        $env:BROWSER_SLOW_MS = "700"
                        $env:PYTHONUNBUFFERED = "1"
                        # Native stderr includes Django's normal test output.
                        $oldPreference = $ErrorActionPreference
                        try {
                            $ErrorActionPreference = "Continue"
                            & $python manage.py test browser_tests.smoke --verbosity 2 2>&1 | Tee-Object -FilePath $log
                            $exitCode = $LASTEXITCODE
                        } finally { $ErrorActionPreference = $oldPreference }
                        Write-Host "Test exit code: $exitCode | Log: $log"
                        if ($exitCode -ne 0) { Write-Warning "Tests failed. Review log; restart watcher to retry current master." }
                    } finally {
                        foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name,$previous[$name],"Process") }
                        Pop-Location
                    }
                }
            }
        } catch { Write-Warning $_.Exception.Message }
        Start-Sleep -Seconds $IntervalSeconds
    }
} finally {
    if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
}
