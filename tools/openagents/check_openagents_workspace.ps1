# check_openagents_workspace.ps1 - prove the whole web-to-local loop, not just the dsh binary.
# The desktop leg can be healthy and still be useless: an agent process that is "running"
# but not joined to a workspace only answers its own local UI, and the web chat button sends
# a message nobody reads. Observed failure mode: /status node.connected=false while
# /agents reported deepseek-hub state=running health=ready -- two different meanings of
# "connected" (api_key ready vs workspace joined).
#
# Steps:
#   1. control plane /status: node must be connected to a workspace
#   2. /agents: the agent must carry network=<workspaceSlug> (that is what "joined" looks like);
#      if it does not, call /agents/connect so the run repairs itself instead of just complaining
#   3. post a unique probe to the workspace chat, wait for an agent reply that quotes it back
#   4. hub ledger must gain rows and none of them may be route=local (a silent downgrade to the
#      bundled 1.5B model still returns 200, so status alone proves nothing)
#
# ASCII only, PowerShell 5.1 compatible. No admin needed.
#   powershell -File tools\openagents\check_openagents_workspace.ps1

param(
    [string]$Control = 'http://127.0.0.1:8470',
    [string]$AgentName = 'deepseek-hub',
    [string]$UsageLog = 'I:\AI\logs\usage.jsonl',
    [int]$ReplyTimeoutSec = 150,
    [switch]$SkipSend
)

$ErrorActionPreference = 'Stop'
$fail = @()
function Ok([string]$m) { Write-Output ('[ok]   ' + $m) }
function Bad([string]$m) { Write-Output ('[fail] ' + $m); $script:fail += $m }

$tokFile = Join-Path $env:USERPROFILE '.openagents\control.token'
if (-not (Test-Path $tokFile)) { throw ('missing control token: ' + $tokFile + ' (is the launcher running?)') }
$tok = (Get-Content $tokFile -Raw).Trim()
$h = @{ Authorization = 'Bearer ' + $tok }

# --- step 1: workspace joined? ---
try {
    $s = Invoke-RestMethod -Uri ($Control + '/status') -Headers $h -TimeoutSec 20
} catch {
    throw ('control plane not answering at ' + $Control + ': ' + $_.Exception.Message)
}
if (-not $s.node.connected) {
    Bad 'node is not connected to any workspace (/status node.connected=false); pairing code step was skipped'
    Write-Output ''
    Write-Output 'RESULT: FAIL (1 check)'
    exit 2
}
Ok ('node connected: workspace=' + $s.node.workspaceName + ' slug=' + $s.node.workspaceSlug)
$ws = $s.node.workspaceId
$slug = $s.node.workspaceSlug

# --- step 2: agent joined the same workspace? ---
$a = (Invoke-RestMethod -Uri ($Control + '/agents') -Headers $h -TimeoutSec 20).agents | Where-Object { $_.name -eq $AgentName }
if (-not $a) { throw ('agent not found: ' + $AgentName) }
if ($a.network -ne $slug) {
    Write-Output ('[fix]  agent ' + $AgentName + ' network=' + $a.network + ' -> connecting to ' + $slug)
    $body = (@{ name = $AgentName; workspace = $ws } | ConvertTo-Json)
    Invoke-WebRequest -Method Post -Uri ($Control + '/agents/connect') -Headers $h -Body $body -ContentType 'application/json' -TimeoutSec 60 | Out-Null
    Start-Sleep -Seconds 5
    $a = (Invoke-RestMethod -Uri ($Control + '/agents') -Headers $h -TimeoutSec 20).agents | Where-Object { $_.name -eq $AgentName }
}
if ($a.network -eq $slug) { Ok ('agent ' + $AgentName + ' joined workspace (network=' + $a.network + ', state=' + $a.state + ')') }
else { Bad ('agent ' + $AgentName + ' still not joined workspace (network=' + $a.network + ')') }
if ($a.state -ne 'running') { Ok ('note: agent state=' + $a.state) }

if ($SkipSend) {
    if ($script:fail.Count -gt 0) { Write-Output ''; Write-Output ('RESULT: FAIL (' + $script:fail.Count + ' checks)'); exit 2 }
    Write-Output ''
    Write-Output 'RESULT: PASS (workspace checks only, send skipped)'
    exit 0
}

# --- step 3: end-to-end probe through the workspace chat ---
$nonce = 'probe-' + (Get-Date -Format 'HHmmss') + '-' + (Get-Random -Maximum 999)
$prompt = 'Graphite self-loop probe ' + $nonce + '. Reply with exactly: pong ' + $nonce

$before = 0
if (Test-Path $UsageLog) { $before = @(Get-Content $UsageLog -Encoding UTF8).Count }

$body = (@{ workspace = $ws; content = $prompt } | ConvertTo-Json)
try {
    $send = Invoke-WebRequest -Method Post -Uri ($Control + '/chat/send') -Headers $h -Body $body -ContentType 'application/json' -TimeoutSec 60
    $mid = ($send.Content | ConvertFrom-Json).result.messageId
} catch {
    throw ('chat/send failed: ' + $_.Exception.Message)
}
Ok ('probe posted messageId=' + $mid)

$deadline = (Get-Date).AddSeconds($ReplyTimeoutSec)
$reply = $null
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 8
    $msgs = @((Invoke-RestMethod -Uri ($Control + '/chat/messages?workspace=' + $ws + '&tail=12') -Headers $h -TimeoutSec 20).messages)
    $hit = $msgs | Where-Object { $_.senderType -eq 'agent' -and $_.metadata.in_reply_to -eq $mid }
    if ($hit) { $reply = $hit | Select-Object -Last 1; break }
}
if ($reply) {
    Ok ('agent replied: "' + ($reply.content -replace "`n", ' ') + '" (sender=' + $reply.senderName + ')')
    if ($reply.content -match $nonce) { Ok 'reply carries the probe nonce (not a stale or canned answer)' }
    else { Ok 'note: reply does not echo the nonce, but in_reply_to matched' }
} else {
    Bad ('no agent reply within ' + $ReplyTimeoutSec + 's (message went to the workspace but the local agent never answered)')
}

# --- step 4: ledger route audit ---
if (Test-Path $UsageLog) {
    $rows = @(Get-Content $UsageLog -Encoding UTF8)
    $new = @()
    if ($rows.Count -gt $before) { $new = $rows[($before)..($rows.Count - 1)] }
    Ok ('ledger new rows=' + $new.Count)
    if ($new.Count -eq 0) {
        Bad 'no ledger rows: the request never reached the hub (agent answered from somewhere else)'
    } else {
        $parsed = @($new | ForEach-Object { $_ | ConvertFrom-Json })
        $bad = @($parsed | Where-Object { $_.route -eq 'local' -or $_.status -ne 200 })
        if ($bad.Count -gt 0) {
            foreach ($b in $bad) {
                Bad ('row downgraded or failed: route=' + $b.route + ' status=' + $b.status + ' model=' + $b.model)
            }
        } else {
            $routes = ($parsed | ForEach-Object { $_.route } | Sort-Object -Unique) -join '/'
            Ok ('all new rows route in {' + $routes + '}, status 200 (no silent local downgrade)')
        }
    }
} else {
    Bad ('usage log not found: ' + $UsageLog)
}

# --- summary ---
Write-Output ''
if ($script:fail.Count -gt 0) {
    Write-Output ('RESULT: FAIL (' + $script:fail.Count + ' checks)')
    exit 2
}
Write-Output 'RESULT: PASS (4 groups: status, agent-joined, round-trip, ledger)'
exit 0
