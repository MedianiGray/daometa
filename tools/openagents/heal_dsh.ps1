# heal_dsh.ps1
# Detects "dispatch but stuck" for the OpenAgents deepseek agent and releases it.
# Signal: daemon.log has "Running DeepSeek Harness" at time T, but usage.jsonl has
# no row from client deepseek-harness after T. That was docs/162's failure mode.
# Exit: 0 healthy or pending, 3 stalled (detect only), 4 stalled and reset done, 2 no evidence.

param(
    [int]$BudgetSec = 120,
    [int]$IdleWindowSec = 900,
    [switch]$Auto,
    [int]$ReadyBudgetSec = 60,
    [string]$DaemonLog,
    [string]$Ledger
)

$ErrorActionPreference = 'Stop'
$dlog = if ($DaemonLog) { $DaemonLog } else { Join-Path $env:USERPROFILE '.openagents\daemon.log' }
$ledger = if ($Ledger) { $Ledger } else { 'I:\AI\logs\usage.jsonl' }

if (-not (Test-Path -LiteralPath $dlog -PathType Leaf)) { Write-Output "NO daemon.log: $dlog"; exit 2 }

$lastRun = $null
foreach ($l in (Get-Content -LiteralPath $dlog -Encoding UTF8 -Tail 400)) {
    if ($l -match 'Running DeepSeek Harness') { $lastRun = $l }
}
if (-not $lastRun) { Write-Output 'NO dispatch found in daemon.log tail'; exit 2 }

$m = [regex]::Match($lastRun, '(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)Z')
if (-not $m.Success) { Write-Output 'cannot parse dispatch time'; exit 2 }
$utc = [DateTime]::Parse($m.Groups[1].Value, [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::AdjustToUniversal)
$runAt = $utc.ToLocalTime()
Write-Output ("dispatch : " + $runAt.ToString('yyyy-MM-dd HH:mm:ss') + "  (local)")

$since = $runAt.AddSeconds(-5)
$hit = $null
if (Test-Path -LiteralPath $ledger -PathType Leaf) {
    foreach ($l in (Get-Content -LiteralPath $ledger -Encoding UTF8 -Tail 300)) {
        if ($l -notmatch 'deepseek-harness') { continue }
        $j = $null
        try { $j = $l | ConvertFrom-Json } catch { continue }
        if (-not $j.ts) { continue }
        $ts = $null
        try { $ts = [DateTime]::Parse($j.ts, [Globalization.CultureInfo]::InvariantCulture) } catch { continue }
        if ($ts -ge $since) { $hit = $j; break }
    }
}

if ($hit) {
    Write-Output ("ledger   : hit at " + $hit.ts + " route=" + $hit.route + " status=" + $hit.status)
    Write-Output 'verdict  : healthy'
    exit 0
}

$age = ((Get-Date) - $runAt).TotalSeconds
Write-Output ("ledger   : no deepseek-harness row since dispatch (" + [int]$age + " s ago)")
if ($age -gt $IdleWindowSec) {
    Write-Output 'verdict  : idle, dispatch too old to judge a transient stall'
    exit 0
}
if ($age -lt $BudgetSec) {
    Write-Output 'verdict  : pending, still inside budget'
    exit 0
}

Write-Output 'verdict  : STALLED'
if (-not $Auto) {
    Write-Output 'action   : detect only (-Auto to reset via reset_dsh_state.ps1)'
    exit 3
}

$reset = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'reset_dsh_state.ps1'
if (-not (Test-Path -LiteralPath $reset -PathType Leaf)) { Write-Output "MISSING: $reset"; exit 3 }
Write-Output 'action   : resetting private state'
& $reset -ReadyBudgetSec $ReadyBudgetSec
$rc = $LASTEXITCODE
Write-Output ("reset    : exit " + $rc)
if ($rc -eq 0) { exit 0 }
exit 4
