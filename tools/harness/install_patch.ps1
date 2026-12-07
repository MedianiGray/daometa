# Install the daometa hub 8400 patch into the DeepSeek Harness home.
# Safe to re-run. Existing home patch is backed up, never merged.
$ErrorActionPreference = 'Stop'

$home_dsh = Join-Path $env:USERPROFILE '.dsh'
if ($env:DSH_HOME) { $home_dsh = $env:DSH_HOME }
$target = Join-Path $home_dsh 'cordis.patch.yml'
$src    = Join-Path $PSScriptRoot 'cordis.patch.yml'

if (-not (Test-Path $src)) { throw "missing source: $src" }

# Root fix: DeepSeek Harness crashes at startup with
#   ENOENT mkdir C:\Users\<user>\.dsh\profiles\desktop
# when the home directory does not exist yet.
if (-not (Test-Path $home_dsh)) {
    New-Item -ItemType Directory -Path $home_dsh -Force | Out-Null
    Write-Output "created $home_dsh"
}

if (Test-Path $target) {
    $bak = $target + '.bak-' + (Get-Date -Format 'yyyyMMdd_HHmmss')
    Copy-Item $target $bak -Force
    Write-Output "backed up -> $bak"
}

Copy-Item $src $target -Force
$bytes = [IO.File]::ReadAllBytes($target)
Write-Output ("installed {0} ({1} bytes, BOM={2})" -f $target, $bytes.Length, ($bytes[0] -eq 0xEF))

# Hub must be up, otherwise every request from the harness fails.
try {
    $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8400/api/routes' -UseBasicParsing -TimeoutSec 8
    Write-Output ("hub 8400: " + $r.StatusCode)
} catch {
    Write-Output ("hub 8400: DOWN (" + $_.Exception.Message + ") - run: I:\AI\tokenhub\hub.ps1 up")
}
