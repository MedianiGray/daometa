# ensure_dsh_ready.ps1 -- put an OpenAgents adapter back into a usable slot.
#
# Why this exists: the deepseek-hub adapter reinstalls its runtime (~5 min) when
# it cannot read the installed dsh version. That read only fails while an
# earlier install is rewriting node_modules -- a self-feeding loop, not a
# version mismatch (docs/161). The rule this script encodes:
#   1. never send `start` while an install is in flight;
#   2. if the slot is stuck at running-but-not-ready, stop, wait, start;
#   3. report a machine-readable exit code so callers can decide.
#
# Exit codes: 0 ready / 2 gave up waiting on an install / 3 start failed
#             4 never became ready within the poll budget / 5 control plane down

param(
    [string[]]$Names = @('deepseek-hub'),
    [int]$InstallWaitSec = 120,
    [int]$ReadyBudgetSec = 180,
    [int]$RestartGapSec = 12
)

$ErrorActionPreference = 'Stop'
# `-File script -Names a,b` arrives as ONE string; split it so both calling
# styles (array from a PS prompt, comma string from cmd) behave the same.
$Names = @($Names | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$root = Join-Path $env:USERPROFILE '.openagents'
$tokenPath = Join-Path $root 'control.token'
$daemonLog = Join-Path $root 'daemon.log'
$base = 'http://127.0.0.1:8470'

function Say($s) { Write-Output ('[' + (Get-Date -Format 'HH:mm:ss') + '] ' + $s) }

function Invoke-Ctl($method, $path, $body) {
    $h = @{ Authorization = 'Bearer ' + (([IO.File]::ReadAllText($tokenPath)).Trim()) }
    $req = @{ Uri = ($base + $path); Headers = $h; TimeoutSec = 25; UseBasicParsing = $true; Method = $method }
    if ($body) {
        $req.ContentType = 'application/json; charset=utf-8'
        $req.Body = [Text.Encoding]::UTF8.GetBytes($body)
    }
    $r = Invoke-WebRequest @req
    return ([Text.Encoding]::UTF8.GetString($r.RawContentStream.ToArray()))
}

function Get-AgentState($name) {
    $raw = Invoke-Ctl 'Get' '/agents' $null
    $o = $raw | ConvertFrom-Json
    return ($o.agents | Where-Object { $_.name -eq $name } | Select-Object -First 1)
}

function Test-InstallInFlight {
    if (-not (Test-Path $daemonLog)) { return $false }
    # tail the log without holding a lock: read the last 200 lines only
    $tail = (Get-Content -LiteralPath $daemonLog -Tail 200 -Encoding UTF8 -ErrorAction SilentlyContinue) -join "`n"
    if ($tail -match 'npm-cli\.js install') {
        # an install line is the marker; it is over once a resolved/online line
        # appears after it in the same tail
        $idxInstall = $tail.LastIndexOf('npm-cli.js install')
        $idxDone = $tail.LastIndexOf('resolved (node')
        if ($idxInstall -ge 0 -and $idxDone -gt $idxInstall) { return $false }
        return $true
    }
    return $false
}

# ---------- control plane ----------
if (-not (Test-Path $tokenPath)) { Say 'control.token missing -- OpenAgents is not running'; exit 5 }
try { $null = Invoke-Ctl 'Get' '/status' $null } catch { Say ('control plane unreachable: ' + $_.Exception.Message); exit 5 }

# ---------- wait out any install ----------
if (Test-InstallInFlight) {
    Say 'an install is in flight (npm-cli.js install with no resolved line yet); waiting'
    $deadline = (Get-Date).AddSeconds($InstallWaitSec)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 15
        if (-not (Test-InstallInFlight)) { Say 'install finished'; break }
    }
    if (Test-InstallInFlight) { Say ('install still running after ' + $InstallWaitSec + 's -- not touching the slot'); exit 2 }
} else {
    Say 'no install in flight'
}

# ---------- per agent ----------
$bad = 0
foreach ($n in $Names) {
    $a = Get-AgentState $n
    if (-not $a) { Say ($n + ': not registered'); $bad++; continue }
    if ($a.state -eq 'running' -and $a.health.ready) { Say ($n + ': ready (ver=' + $a.health.version + ')'); continue }

    Say ($n + ': state=' + $a.state + ' ready=' + $a.health.ready + ' reason=' + $a.health.reason + ' -- restarting')
    try { $null = Invoke-Ctl 'Post' '/agents/stop' ('{"name":"' + $n + '"}') } catch { Say ('stop failed: ' + $_.Exception.Message) }
    Start-Sleep -Seconds $RestartGapSec
    try { $null = Invoke-Ctl 'Post' '/agents/start' ('{"name":"' + $n + '"}') } catch { Say ('start failed: ' + $_.Exception.Message); $bad++; continue }

    $deadline = (Get-Date).AddSeconds($ReadyBudgetSec)
    $ready = $false
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 10
        $a2 = Get-AgentState $n
        Say ($n + ': ' + $a2.state + ' ready=' + $a2.health.ready + ' ver=' + $a2.health.version)
        if ($a2.state -eq 'running' -and $a2.health.ready) { $ready = $true; break }
        if (Test-InstallInFlight) { Say ($n + ': install appeared -- waiting it out'); break }
    }
    if ($ready) { Say ($n + ': ready after restart') } else { Say ($n + ': NOT ready within ' + $ReadyBudgetSec + 's'); $bad++ }
}

if ($bad -gt 0) { exit 4 }
exit 0
