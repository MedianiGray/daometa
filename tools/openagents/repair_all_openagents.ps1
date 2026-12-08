# One-shot repair + proof for the OpenAgents -> 8400 self-loop.
#
# Steps:
#   1. managed node runtime   (fix_managed_node.ps1)
#   2. optional credential hygiene (clean_dsh_platform_token.ps1, needs -CleanToken)
#   3. control plane          (start_openagents_control.ps1; healthy-first, no needless restart)
#   4. per-agent env          (LLM_*/DEEPSEEK_* -> 127.0.0.1:8400/v1), retried
#   5. restart + readiness    (poll /agents until health.ready)
#   6. proof                  (one probe per agent by name, per-client ledger rows)
#
# Why per-agent: a single shared stamp plus "any message contains it" passes when one
# agent answers and the other is dead. 2026-12-08: opencode replied, deepseek hung for
# 7 minutes and finally exited 0xFFFFFFFF, and the old script still printed PASS.
#
# ASCII-only on purpose: PowerShell 5.1 reads .ps1 as ANSI.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\openagents\repair_all_openagents.ps1
#   powershell -ExecutionPolicy Bypass -File tools\openagents\repair_all_openagents.ps1 -CleanToken
#   powershell -ExecutionPolicy Bypass -File tools\openagents\repair_all_openagents.ps1 -SkipNodeFix -NoProbe

param(
    [int]$Port = 8470,
    [string]$WorkspaceId = '8166d7e0-1b20-4d85-b0e9-669e350b0163',
    [string]$Ledger = 'I:\AI\logs\usage.jsonl',
    [string]$ArkModel = 'ark/doubao-seed-2-1-turbo-260628',
    [string]$OpenCodeModel = 'hub8400/ark-turbo',
    [string]$HubBase = 'http://127.0.0.1:8400/v1',
    [string]$HubKey = 'hub-local-8400',
    [int]$ProbeWait = 300,
    [switch]$SkipNodeFix,
    [switch]$CleanToken,
    [switch]$ForceRestart,
    [switch]$NoProbe
)

$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$results = New-Object System.Collections.Generic.List[object]
function Note($step, $state, $detail) {
    $results.Add([pscustomobject]@{ Step = $step; State = $state; Detail = $detail })
    Write-Host ("[{0}] {1} - {2}" -f $state, $step, $detail)
}

# ---------- 1. runtime ----------
if ($SkipNodeFix) {
    Note 'managed-node' 'SKIP' 'skipped by flag'
} else {
    $fix = Join-Path $here 'fix_managed_node.ps1'
    if (Test-Path -LiteralPath $fix) {
        & powershell -NoProfile -ExecutionPolicy Bypass -File $fix | ForEach-Object { Write-Host $_ }
        if ($LASTEXITCODE -eq 0) { Note 'managed-node' 'PASS' 'node.exe satisfies 22.19+/24' }
        else { Note 'managed-node' 'FAIL' ("exit=" + $LASTEXITCODE) }
    } else {
        Note 'managed-node' 'FAIL' 'fix_managed_node.ps1 not found'
    }
}

# ---------- 2. credential hygiene ----------
if ($CleanToken) {
    $clean = Join-Path $here 'clean_dsh_platform_token.ps1'
    if (Test-Path -LiteralPath $clean) {
        & powershell -NoProfile -ExecutionPolicy Bypass -File $clean | ForEach-Object { Write-Host $_ }
        if ($LASTEXITCODE -eq 0) { Note 'dsh-token' 'PASS' 'platform records commented out' }
        else { Note 'dsh-token' 'FAIL' ("exit=" + $LASTEXITCODE) }
    } else {
        Note 'dsh-token' 'FAIL' 'clean_dsh_platform_token.ps1 not found'
    }
} else {
    Note 'dsh-token' 'SKIP' 'use -CleanToken to comment out the platform records'
}

# ---------- 3. control plane ----------
$starter = Join-Path $here 'start_openagents_control.ps1'
if (-not (Test-Path -LiteralPath $starter)) {
    Note 'control-plane' 'FAIL' 'start_openagents_control.ps1 not found'
} else {
    $childArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $starter, '-Port', $Port)
    if ($ForceRestart) { $childArgs += '-Restart' }
    & powershell @childArgs | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -eq 0) { Note 'control-plane' 'PASS' ("127.0.0.1:$Port up, token re-read") }
    else { Note 'control-plane' 'FAIL' ("exit=" + $LASTEXITCODE) }
}

$tokenFile = Join-Path $HOME '.openagents\control.token'
$tok = [IO.File]::ReadAllText($tokenFile).Trim()
$hdr = @{ Authorization = 'Bearer ' + $tok }

function Invoke-Json($method, $path, $bodyObj, $timeout) {
    $u = "http://127.0.0.1:$Port$path"
    if ($null -eq $bodyObj) {
        return Invoke-RestMethod -Uri $u -Method $method -Headers $hdr -TimeoutSec $timeout
    }
    return Invoke-RestMethod -Uri $u -Method $method -Headers $hdr -ContentType 'application/json' `
        -Body ($bodyObj | ConvertTo-Json -Compress) -TimeoutSec $timeout
}

# ---------- 4. agent env ----------
$envs = @(
    @{ name = 'opencode-hub'; env = @{ LLM_API_KEY = $HubKey; LLM_BASE_URL = $HubBase; LLM_MODEL = $OpenCodeModel } },
    @{ name = 'deepseek-hub'; env = @{ DEEPSEEK_API_KEY = $HubKey; DEEPSEEK_BASE_URL = $HubBase; DEEPSEEK_MODEL = $ArkModel } }
)
foreach ($e in $envs) {
    $ok = $false
    for ($try = 1; $try -le 3 -and -not $ok; $try++) {
        try {
            $null = Invoke-Json 'Post' '/agents/env' $e 20
            $ok = $true
        } catch {
            if ($try -eq 3) { Note ('env:' + $e.name) 'FAIL' $_.Exception.Message }
            else { Start-Sleep -Seconds 5 }
        }
    }
    if ($ok) { Note ('env:' + $e.name) 'PASS' 'written' }
}

# ---------- 5. start + readiness ----------
# Do NOT stop/start blindly. Writing env makes the daemon reload and restart the
# adapter itself ("Reload: restarted (config changed)"). A following stop+start
# then lands on a stale "already running" flag, skips the start, and the trailing
# stop leaves the adapter dead (2026-12-08 04:06: opencode ended state=stopped).
# So: read state first, start only what is not running, then poll both to ready.
function Get-AgentMap([int]$p) {
    $m = @{}
    try {
        $ag = (Invoke-Json 'Get' '/agents' $null 10).agents
        foreach ($a in $ag) { $m[$a.name] = $a }
    } catch { }
    return $m
}

$amap = Get-AgentMap $Port
foreach ($nm in @('deepseek-hub', 'opencode-hub')) {
    $cur = $amap[$nm]
    if ($cur -and [string]$cur.state -eq 'running') {
        Note ('start:' + $nm) 'SKIP' 'already running'
        continue
    }
    try {
        $null = Invoke-Json 'Post' '/agents/start' @{ name = $nm } 60
        Note ('start:' + $nm) 'PASS' 'sent'
    } catch { Note ('start:' + $nm) 'FAIL' $_.Exception.Message }
    Start-Sleep -Seconds 3
}

$readyNames = @{}
$deadline = (Get-Date).AddSeconds(150)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 6
    $amap = Get-AgentMap $Port
    foreach ($nm in @('deepseek-hub', 'opencode-hub')) {
        $a = $amap[$nm]
        if ($a -and [string]$a.state -eq 'running' -and $a.health -and $a.health.ready) {
            $readyNames[$nm] = ("state=running model={0}" -f $a.model)
        }
    }
    if ($readyNames.Count -ge 2) { break }
    # one retry: covers "start skipped because a reload was still in flight"
    foreach ($nm in @('deepseek-hub', 'opencode-hub')) {
        $a = $amap[$nm]
        if (-not $readyNames.ContainsKey($nm) -and $a -and [string]$a.state -ne 'running') {
            try { $null = Invoke-Json 'Post' '/agents/start' @{ name = $nm } 30 } catch { }
        }
    }
}
foreach ($nm in @('deepseek-hub', 'opencode-hub')) {
    if ($readyNames.ContainsKey($nm)) { Note ('agent:' + $nm) 'PASS' $readyNames[$nm] }
    else { Note ('agent:' + $nm) 'FAIL' 'not running+ready within 150s' }
}

# ---------- 6. proof ----------
if ($NoProbe) {
    Note 'probe' 'SKIP' 'skipped by flag'
} else {
    $probeStart = (Get-Date).AddSeconds(-5)
    $stamps = @{}
    foreach ($nm in @('opencode-hub', 'deepseek-hub')) {
        $stamps[$nm] = 'pong ' + $nm.Substring(0, 3) + '-' + (Get-Date -Format 'HHmmss')
        try {
            $null = Invoke-Json 'Post' '/chat/send' @{ workspace = $WorkspaceId; content = ('Reply with exactly: ' + $stamps[$nm]); agent = $nm } 25
            Note ('send:' + $nm) 'PASS' $stamps[$nm]
        } catch { Note ('send:' + $nm) 'FAIL' $_.Exception.Message }
    }

    $answered = @{}
    $deadline = (Get-Date).AddSeconds($ProbeWait)
    while ((Get-Date) -lt $deadline -and $answered.Count -lt 2) {
        Start-Sleep -Seconds 8
        try {
            $msgs = (Invoke-Json 'Get' ("/chat/messages?workspace=" + $WorkspaceId + '&limit=20') $null 15).messages
            foreach ($m in $msgs) {
                $sn = [string]$m.senderName
                if (-not $stamps.ContainsKey($sn)) { continue }
                if ([string]$m.content -like ('*' + $stamps[$sn] + '*')) { $answered[$sn] = $true }
            }
        } catch { }
    }
    foreach ($nm in @('opencode-hub', 'deepseek-hub')) {
        if ($answered.ContainsKey($nm)) { Note ('reply:' + $nm) 'PASS' ('got ' + $stamps[$nm]) }
        else { Note ('reply:' + $nm) 'FAIL' ('no reply within ' + $ProbeWait + 's (see daemon.log)') }
    }

    # ledger proof: rows written after the probe, grouped by the client label each
    # agent sends. A count-delta races with the writer; a timestamp filter does not.
    Start-Sleep -Seconds 3
    $rows = @()
    if (Test-Path -LiteralPath $Ledger) {
        $rows = Get-Content -LiteralPath $Ledger -Encoding UTF8
    }
    $clientMap = @{ 'opencode-hub' = 'opencode/'; 'deepseek-hub' = 'deepseek-harness/' }
    $hits = @{ 'opencode-hub' = 0; 'deepseek-hub' = 0 }
    foreach ($r in $rows) {
        try {
            $o = $r | ConvertFrom-Json
            $t = [datetime]::ParseExact($o.ts, 'yyyy-MM-ddTHH:mm:ss', $null)
            if ($t -lt $probeStart) { continue }
            foreach ($nm in $clientMap.Keys) {
                if ([string]$o.client -like ($clientMap[$nm] + '*')) { $hits[$nm]++ }
            }
        } catch { }
    }
    foreach ($nm in @('opencode-hub', 'deepseek-hub')) {
        if ($hits[$nm] -gt 0) { Note ('ledger:' + $nm) 'PASS' ("rows=" + $hits[$nm] + " client=" + $clientMap[$nm] + '*') }
        else { Note ('ledger:' + $nm) 'FAIL' ('no row from ' + $clientMap[$nm] + '* since probe') }
    }
}

# ---------- summary ----------
Write-Host ''
Write-Host '==== SUMMARY ===='
$fail = 0
foreach ($r in $results) {
    Write-Host ("{0,-24} {1,-5} {2}" -f $r.Step, $r.State, $r.Detail)
    if ($r.State -eq 'FAIL') { $fail++ }
}
Write-Host ("FAILURES: " + $fail)
if ($fail -eq 0) { Write-Host 'ALL PASS'; exit 0 }
exit 1
