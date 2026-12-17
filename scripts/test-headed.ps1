$ErrorActionPreference = "Stop"
$names = @("DB_ENGINE", "DJANGO_DEBUG", "USE_HTTPS", "DJANGO_SECRET_KEY", "BROWSER_HEADED", "BROWSER_SLOW_MS")
$previous = @{}
foreach ($name in $names) { $previous[$name] = [Environment]::GetEnvironmentVariable($name, "Process") }
Push-Location (Join-Path $PSScriptRoot "..")
try {
    $env:DB_ENGINE = "sqlite"
    $env:DJANGO_DEBUG = "True"
    $env:USE_HTTPS = "False"
    $env:DJANGO_SECRET_KEY = "local-browser-test-only"
    $env:BROWSER_HEADED = "1"
    $env:BROWSER_SLOW_MS = "700"
    python manage.py test browser_tests.smoke --verbosity 2
    if ($LASTEXITCODE -ne 0) { throw "Browser tests failed: $LASTEXITCODE" }
} finally {
    Pop-Location
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $previous[$name], "Process") }
}
