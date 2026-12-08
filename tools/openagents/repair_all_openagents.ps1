# One-shot repair + verification for the OpenAgents local leg.
#
# Chains the three independent fault points documented in docs/156:
#   1. managed Node runtime missing / too old          -> fix_managed_node.ps1
#   2. control plane never started (no --control-port)  -> start_openagents_control.ps1
#      plus its token is rewritten on start              -> re-read token after wait
#   3. opencode LLM_MODEL must be <provider>/<model>     -> /agents/env + restart
# and then proves the chain end to end: probe -> reply -> ledger client label.
#
# ASCII-only on purpose: PowerShell 5.1 reads .ps1 as ANSI.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\openagents\repair_all_openagents.ps1
#   powershell -ExecutionPolicy Bypass -File tools\openagents\repair_all_openagents.ps1 -SkipNodeFix -NoProbe

param(
    [int]$Port = 8470,
    [string]$WorkspaceId = '8166d7e0-1b20-4d85-b0e9-669e350b0163',
    [string]$Ledger = 'I:\AI\logs\usage.jsonl',
    [string]$ArkModel = 'ark/doubao-seed-2-1-turbo-260628',
    [string]$OpenCodeModel = 'hub8400/ark-turbo',
    [string]$HubBase = 'http://127.0.0.1:8400/v1',
    [string]$HubKey = 'hub-local-8400',
    [switch]$SkipNodeFix,
    [switch]$CleanToken,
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
        else { Note 'managed-node' 'FAIL' "exit=$LASTEXITCODE" }
    } else {
        Note 'managed-node' 'FAIL' 'fix_managed_node.ps1 not found'
    }
}

# ---------- 2. optional credential hygiene ----------
if ($CleanToken) {
    $clean = Join-Path $here 'clean_dsh_platform_token.ps1'
    if (Test-Path -LiteralPath $clean) {
        & powershell -NoProfile -ExecutionPolicy Bypass -File $clean | ForEach-Object { Write-Host $_ }
        if ($LASTEXITCODE -eq 0) { Note 'dsh-token' 'PASS' 'platform block commented out' }
        else { Note 'dsh-token' 'FAIL' "exit=$LASTEXITCODE" }
    } else {
        Note 'dsh-token' 'FAIL' 'clean_dsh_platform_token.ps1 not found'
    }
} else {
    Note 'dsh-token' 'SKIP' 'use -CleanToken to comment out the platform block'
}

# ---------- 3. control plane ----------
$starter = Join-Path $here 'start_openagents_control.ps1'
if (-not (Test-Path -LiteralPath $starter)) {
    Note 'control-plane' 'FAIL' 'start_openagents_control.ps1 not found'
} else {
    Get-Process -Name OpenAgents, 'OpenAgents-1.1.19-win-x64-portable' -ErrorAction SilentlyContinue |
        ForEach-Object { $_.Kill() }
    Start-Sleep -Seconds 4
    & powershell -NoProfile -ExecutionPolicy Bypass -File $starter -Port $Port -Restart | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -eq 0) { Note 'control-plane' 'PASS' "127.0.0.1:$Port up, token re-read" }
    else { Note 'control-plane' 'FAIL' "exit=$LASTEXITCODE" }
}

$tokenFile = Join-Path $HOME '.openagents\control.token'
$tok = [IO.File]::ReadAllText($tokenFile).Trim()
$hdr = @{ Authorization = 'Bearer ' + $tok }

# ---------- 4. agent env ----------
$envs = @(
    @{ name = 'opencode-hub'; env = @{ LLM_API_KEY = $HubKey; LLM_BASE_URL = $HubBase; LLM_MODEL = $OpenCodeModel } },
    @{ name = 'deepseek-hub'; env = @{ DEEPSEEK_API_KEY = $HubKey; DEEPSEEK_BASE_URL = $HubBase; DEEPSEEK_MODEL = $ArkModel } }
)
foreach ($e in $envs) {
    try {
        $body = $e | ConvertTo-Json -Depth 5
        $null = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/agents/env" -Method Post -Headers $hdr `
            -ContentType 'application/json' -Body $body -TimeoutSec 20
        Note ('env:' + $e.name) 'PASS' 'written'
    } catch { Note ('env:' + $e.name) 'FAIL' $_.Exception.Message }
}

# ---------- 5. restart agents ----------
foreach ($nm in @('deepseek-hub', 'opencode-hub')) {
    foreach ($act in @('stop', 'start')) {
        try {
            $b = @{ name = $nm } | ConvertTo-Json
            $null = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/agents/$act" -Method Post -Headers $hdr `
                -ContentType 'application/json' -Body $b -TimeoutSec 60
        } catch { }
        Start-Sleep -Seconds 4
    }
}
Start-Sleep -Seconds 8

$agents = @()
try {
    $agents = (Invoke-RestMethod -Uri "http://127.0.0.1:$Port/agents" -Headers $hdr -TimeoutSec 10).agents
} catch { Note 'agents-read' 'FAIL' $_.Exception.Message }

foreach ($a in $agents) {
    $ready = $false
    if ($a.health) { $ready = [bool]$a.health.ready }
    if ($ready) { Note ('agent:' + $a.name) 'PASS' ("state={0} model={1}" -f $a.state, $a.model) }
    else { Note ('agent:' + $a.name) 'FAIL' ("state={0} reason={1}" -f $a.state, $a.reason) }
}

# ---------- 6. end-to-end probe ----------
if ($NoProbe) {
    Note 'probe' 'SKIP' 'skipped by flag'
} else {
    $before = 0
    if (Test-Path -LiteralPath $Ledger) { $before = (Get-Content -LiteralPath $Ledger).Count }
    $stamp = 'probe-' + (Get-Date -Format 'HHmmss') + '-' + (Get-Random -Minimum 100 -Maximum 999)
    foreach ($nm in @('opencode-hub', 'deepseek-hub')) {
        try {
            $b = @{ workspace = $WorkspaceId; content = "Reply with exactly: pong $stamp"; agent = $nm } | ConvertTo-Json
            $null = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/chat/send" -Method Post -Headers $hdr `
                -ContentType 'application/json' -Body $b -TimeoutSec 25
            Note ('send:' + $nm) 'PASS' $stamp
        } catch { Note ('send:' + $nm) 'FAIL' $_.Exception.Message }
    }
    Start-Sleep -Seconds 70

    $replyOk = $false
    try {
        $u = "http://127.0.0.1:$Port/chat/messages?workspace=$WorkspaceId" + [char]38 + 'limit=8'
        $msgs = (Invoke-RestMethod -Uri $u -Headers $hdr -TimeoutSec 15).messages
        foreach ($m in $msgs) {
            if ([string]$m.content -match ("pong " + [regex]::Escape($stamp))) { $replyOk = $true }
        }
    } catch { }
    if ($replyOk) { Note 'reply' 'PASS' ("got pong " + $stamp) }
    else { Note 'reply' 'FAIL' 'no matching reply within 70s (check daemon.log)' }

    $after = 0
    if (Test-Path -LiteralPath $Ledger) { $after = (Get-Content -LiteralPath $Ledger).Count }
    if ($after -gt $before) {
        $newRows = Get-Content -LiteralPath $Ledger | Select-Object -Last ($after - $before)
        $clients = $newRows | ForEach-Object { ($_ | ConvertFrom-Json).client } | Sort-Object -Unique
        Note 'ledger' 'PASS' ("+{0} rows, clients: {1}" -f ($after - $before), ($clients -join ' | '))
    } else {
        Note 'ledger' 'FAIL' 'no new ledger rows'
    }
}

# ---------- 7. summary ----------
Write-Host ''
Write-Host '==== SUMMARY ===='
$fail = 0
foreach ($r in $results) {
    Write-Host ("{0,-22} {1,-5} {2}" -f $r.Step, $r.State, $r.Detail)
    if ($r.State -eq 'FAIL') { $fail++ }
}
Write-Host ''
if ($fail -eq 0) { Write-Host 'ALL PASS'; exit 0 }
Write-Host ("FAILURES: " + $fail); exit 1
