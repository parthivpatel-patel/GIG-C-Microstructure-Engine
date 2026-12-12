$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

$NativePath = Join-Path $Root "build\release\python"
if ($env:PYTHONPATH) {
    $env:PYTHONPATH = "$NativePath;$env:PYTHONPATH"
} else {
    $env:PYTHONPATH = $NativePath
}

Write-Host "Starting GIG Workstation from $Root (auto-loading local .env if present)..."
& $Python -m terminal.server
