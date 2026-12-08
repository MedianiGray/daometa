# Install every catalog type that is (a) not installed yet and (b) not marked comingSoon.
#
# Why this exists: passing -Types through `powershell.exe -File ... -Types a b c`
# does not bind as an array. The binder swallows the following tokens, and
# `-MaxWaitSec` ends up receiving the string "aider" (ParameterArgumentTransformationError).
# Passing the array from inside a real PowerShell session is the reliable form.
#
# Two facts learned the hard way (docs/169):
#   - `comingSoon: true` types (goose / mini-swe-agent / nanoclaw / aider) ship an
#     install spec that is not wired up: goose's windows command curls
#     raw.githubusercontent.com and hangs forever without creating a runtimes dir.
#     Asking the control plane for them just burns a 15-minute timeout, so filter
#     them out here and report them instead.
#   - 480 s per type is enough once npm goes through registry.npmmirror.com;
#     a dud that still hasn't landed by then is a real failure, not slow network.
param(
  [int]$MaxWaitSec = 480
)

$logPath = 'I:\AI\logs\install_remaining.log'
function Log($m) {
  $line = ('[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m)
  Add-Content -Path $logPath -Value $line -Encoding UTF8
  Write-Output $line
}

$token = (Get-Content "$env:USERPROFILE\.openagents\control.token" -Raw).Trim()
$hdr = @{ Authorization = "Bearer $token" }
$cat = Invoke-RestMethod 'http://127.0.0.1:8470/catalog' -Headers $hdr -TimeoutSec 60

# Reachability pre-flight. The catalog's windows install command is usually
# `irm <url> | iex` against a vendor host; when that host is blocked the piped
# script just hangs and the runtimes dir never appears, so the install burns the
# full timeout and installs nothing. Measured on this network:
#   raw.githubusercontent.com -> timeout (hermes, goose, openworker fail)
#   ampcode.com               -> hangs (amp fails)
#   cli.kiro.dev / mimo.xiaomi.com -> 200
# A HEAD probe costs a few seconds and saves minutes per blocked vendor, so probe
# first and only queue what answers. `npm install -g` needs no probe (npm already
# goes through registry.npmmirror.com).
# Vendors that answered a HEAD probe but whose installer still hangs on a second
# hop we cannot see (amp's install.ps1 pulls its binary from GitHub releases;
# hermes / openworker / antigravity go straight to GitHub). Measured 2026-12-09:
# amp burned a full 480 s and produced no runtimes dir. Skip them by name so the
# queue keeps moving, and report them as blocked instead of pretending they are done.
$blockedVendors = @('amp', 'hermes', 'openworker', 'antigravity', 'goose')

function Test-InstallHost($x) {
  if ($blockedVendors -contains $x.name) { return 'blocked vendor' }
  if (-not $x.install) { return 'no install spec' }
  $cmd = $x.install.windows
  if (-not $cmd) { return 'no windows command' }
  if ($cmd -match 'npm install') { return 'ok' }
  $m = [regex]::Match($cmd, 'https?://[^\s''"\)]+')
  if (-not $m.Success) { return 'ok' }
  $url = $m.Value
  try {
    $r = Invoke-WebRequest -UseBasicParsing -Method Head -Uri $url -TimeoutSec 10 -ErrorAction Stop
    if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 400) { return 'ok' }
    return ('http ' + $r.StatusCode)
  } catch {
    return ('unreachable ' + $url)
  }
}

$queue = @()
$skipSoon = @()
$skipDone = @()
$skipBlocked = @()
foreach ($x in $cat.catalog) {
  if ($x.installed) { $skipDone += $x.name; continue }
  if ($x.comingSoon) { $skipSoon += $x.name; continue }
  $probe = Test-InstallHost $x
  if ($probe -ne 'ok') { $skipBlocked += ($x.name + ' (' + $probe + ')'); continue }
  $queue += $x.name
}

# openclaw is the heaviest package (600 s once timed out): put it last so a slow
# install cannot hold up the whole queue.
$queue = @($queue | Where-Object { $_ -ne 'openclaw' })
if ($cat.catalog | Where-Object { $_.name -eq 'openclaw' -and -not $_.installed -and -not $_.comingSoon }) { $queue += 'openclaw' }

Log ('queue=' + ($queue -join ','))
if ($skipSoon.Count -gt 0) { Log ('skip comingSoon=' + ($skipSoon -join ',')) }
if ($skipBlocked.Count -gt 0) { Log ('skip host-unreachable=' + ($skipBlocked -join ';')) }
Log ('already installed=' + ($skipDone -join ','))
if ($queue.Count -eq 0) { Log 'nothing to do'; exit 0 }

& (Join-Path $PSScriptRoot 'install_catalog_agents.ps1') -Types $queue -PollSec 15 -MaxWaitSec $MaxWaitSec -CommitGuardGB 20
