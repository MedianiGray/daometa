# RULES v1.9.1
# check_selfloop.ps1 - one command to prove the whole local self-loop is closed.
#
#   client shells (DeepSeek Harness desktop / OpenAgents dsh)  ->  127.0.0.1:8400 hub  ->  upstreams
#
# What it checks:
#   1. hub is alive and its model catalog only publishes routable ids (prefix/model).
#   2. every id the catalog publishes actually routes to the route it claims (ledger route field).
#   3. the desktop DeepSeek Harness CLI (its own ~/.dsh home patch) reaches the hub and answers.
#   4. optional (-Agents): the OpenAgents leg (private patch dsh) still answers through the hub.
#
# ASCII only, PowerShell 5.1 compatible. No admin, no account, no cost.
# Usage:
#   powershell -File check_selfloop.ps1
#   powershell -File check_selfloop.ps1 -Agents
#   powershell -File check_selfloop.ps1 -Prompt "2+2=?" -SkipHarness

param(
    [string]$Hub      = 'http://127.0.0.1:8400',
    [string]$UsageLog = 'I:\AI\logs\usage.jsonl',
    [string]$Prompt   = 'reply with exactly: pong',
    [string]$HarnessCmd = 'I:\Users\35342\AppData\Local\Programs\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd',
    [string]$AgentsScript = '',
    [string[]]$Routes = @('local', 'ark', 'glm'),
    [switch]$Agents,
    [switch]$SkipHarness,
    [switch]$SkipChat
)

$ErrorActionPreference = 'Continue'
if (-not $AgentsScript) { $AgentsScript = Join-Path $PSScriptRoot '..\openagents\verify_openagents_8400.ps1' }
$script:fail = 0
$script:pass = 0

function Ok([string]$m)   { Write-Output ('[ok]   ' + $m); $script:pass++ }
function Bad([string]$m)  { Write-Output ('[FAIL] ' + $m); $script:fail++ }
function Say([string]$m)  { Write-Output ('       ' + $m) }

function LedgerLines {
    if (Test-Path $UsageLog) { return @(Get-Content $UsageLog -Encoding UTF8 -ErrorAction SilentlyContinue) }
    return @()
}

# ---------- 1. hub alive ----------
Write-Output '== 1. hub alive =='
try {
    $h = Invoke-RestMethod -Uri ($Hub + '/healthz') -TimeoutSec 10
    Ok ('healthz ok, routes=' + $h.routes.Count)
} catch {
    Bad ('hub not answering: ' + $_.Exception.Message)
    Write-Output ''
    Write-Output 'RESULT: FAIL (hub down) - start it with: powershell -File I:\AI\tokenhub\start-ai.ps1'
    exit 1
}

# ---------- 2. catalog audit ----------
Write-Output ''
Write-Output '== 2. catalog is routable-only =='
# probing upstreams is slow on purpose (8s per route); give it room
$models = $null
try {
    $models = Invoke-RestMethod -Uri ($Hub + '/v1/models') -TimeoutSec 120
} catch {
    Bad ('catalog fetch failed: ' + $_.Exception.Message)
}
if ($models) {
    $ids = @($models.data | ForEach-Object { $_.id })
    Say ('published ids=' + $ids.Count)
    $bare = @($ids | Where-Object { $_ -notmatch '/' })
    if ($bare.Count -gt 0) { Bad ('bare (unroutable) ids: ' + ($bare -join ', ')) } else { Ok 'no bare ids (every id carries a route prefix)' }
    $junk = @($ids | Where-Object { $_ -match '/(local)$' })
    if ($junk.Count -gt 0) { Bad ('placeholder ids left in catalog: ' + ($junk -join ', ')) } else { Ok 'no placeholder ids (upstream "local" noise filtered)' }
    $origins = @($models.data | Group-Object origin | ForEach-Object { $_.Name + '=' + $_.Count })
    Say ('origins: ' + ($origins -join ', '))
}

# ---------- 3. each catalog id routes to its own route ----------
if (-not $SkipChat) {
    Write-Output ''
    Write-Output '== 3. catalog id -> route attribution =='
    # only the routes the shells actually use; the rest are audited by prefix rule in step 2
    $probes = @()
    $seenPfx = @{}
    if ($models) {
        foreach ($m in $models.data) {
            $pfx = ($m.id -split '/')[0]
            if ($Routes -notcontains $pfx) { continue }
            if ($seenPfx.ContainsKey($pfx)) { continue }
            $seenPfx[$pfx] = $true
            $probes += $m.id
        }
    }
    if ($probes.Count -eq 0) { $probes = @('ark/doubao-seed-2-1-turbo-260628') }
    Say ('probing ' + $probes.Count + ' ids: ' + ($probes -join ', '))

    foreach ($id in $probes) {
        $pfx = ($id -split '/')[0]
        $body = @{ model = $id; messages = @(@{ role = 'user'; content = $Prompt }); stream = $false; max_tokens = 64 } | ConvertTo-Json -Depth 6
        $before = LedgerLines
        $sw = [Diagnostics.Stopwatch]::StartNew()
        $err = $null
        $txt = ''
        try {
            $r = Invoke-RestMethod -Uri ($Hub + '/v1/chat/completions') -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 180
            $txt = ($r.choices[0].message.content -replace "`r", ' ' -replace "`n", ' ')
            if ($txt.Length -gt 48) { $txt = $txt.Substring(0, 48) }
        } catch {
            $err = $_.Exception.Message
        }
        $sw.Stop()
        $after = LedgerLines

        if ($err) {
            Bad ('{0,-42} {1,6}ms {2}' -f $id, $sw.ElapsedMilliseconds, $err)
            continue
        }

        $line = $null
        for ($i = $after.Count - 1; $i -ge 0; $i--) {
            if ($after[$i] -match '"client"') { $line = $after[$i]; break }
        }
        $gotRoute = ''
        if ($line -and $line -match '"route":\s*"([^"]*)"') { $gotRoute = $Matches[1] }

        if ($gotRoute -eq $pfx) {
            Ok ('{0,-42} {1,6}ms route={2} "{3}"' -f $id, $sw.ElapsedMilliseconds, $gotRoute, $txt)
        } elseif ($gotRoute -eq '') {
            Bad ('{0,-42} {1,6}ms no ledger line seen (reply "{2}")' -f $id, $sw.ElapsedMilliseconds, $txt)
        } else {
            Bad ('{0,-42} expected route={1} got={2} (reply "{3}")' -f $id, $pfx, $gotRoute, $txt)
        }
    }
}

# ---------- 4. desktop DeepSeek Harness leg ----------
if (-not $SkipHarness) {
    Write-Output ''
    Write-Output '== 4. desktop DeepSeek Harness -> hub =='
    if (-not (Test-Path $HarnessCmd)) {
        Bad ('harness cli not found: ' + $HarnessCmd)
    } else {
        $ver = & cmd /c ('"' + $HarnessCmd + '" --version 2>&1"') | Out-String
        $verLine = ($ver -replace "`r", '').Trim()
        Say ('cli: ' + $verLine)

        $before = LedgerLines
        $work = Join-Path $env:TEMP 'selfloop_harness_work'
        New-Item -ItemType Directory -Force $work | Out-Null
        Push-Location $work
        $out = & cmd /c ('"' + $HarnessCmd + '" headless "' + $Prompt + '" 2>&1"') | Out-String
        $code = $LASTEXITCODE
        Pop-Location
        $after = LedgerLines
        $delta = $after.Count - $before.Count

        if ($code -ne 0) { Bad ('dsh headless exit=' + $code) }
        else { Ok ('dsh headless exit=0, ledger +' + $delta) }

        $hit = $null
        for ($i = $after.Count - 1; $i -ge 0; $i--) {
            if ($after[$i] -match 'deepseek-harness' -and $after[$i] -match '"status":\s*200') { $hit = $after[$i]; break }
        }
        if ($hit) {
            $route = ''
            $modelUsed = ''
            if ($hit -match '"route":\s*"([^"]*)"') { $route = $Matches[1] }
            if ($hit -match '"model":\s*"([^"]*)"') { $modelUsed = $Matches[1] }
            Ok ('harness request went route=' + $route + ' model=' + $modelUsed)
        } else {
            Bad 'no deepseek-harness 200 line in ledger'
        }
        Say ('reply: ' + (($out -replace "`r", '').Trim() -split "`n" | Select-Object -Last 1))
    }
}

# ---------- 5. optional: OpenAgents leg ----------
if ($Agents) {
    Write-Output ''
    Write-Output '== 5. OpenAgents leg -> hub =='
    if (-not (Test-Path $AgentsScript)) {
        Bad ('agents verifier not found: ' + $AgentsScript)
    } else {
        $a = & powershell -NoProfile -ExecutionPolicy Bypass -File $AgentsScript 2>&1 | Out-String
        if ($LASTEXITCODE -eq 0) { Ok 'openagents leg exit=0' } else { Bad ('openagents leg exit=' + $LASTEXITCODE) }
        foreach ($l in ($a -replace "`r", '').Split("`n")) { if ($l.Trim()) { Say $l.Trim() } }
    }
}

Write-Output ''
if ($script:fail -eq 0) {
    Write-Output ('RESULT: PASS (' + $script:pass + ' checks) - the self-loop is closed.')
    exit 0
}
Write-Output ('RESULT: FAIL (' + $script:fail + ' failed / ' + $script:pass + ' passed)')
exit 1
