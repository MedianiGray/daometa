# bench_agents.ps1 -- run the same prompt set through both OpenAgents legs and
# measure wall time, reply size, and the 8400 ledger footprint per leg.
#
# ASCII only: PS 5.1 reads .ps1 as ANSI, non-ASCII in the script body corrupts.
# Chinese prompts live in bench_prompts.json and are read with an explicit UTF-8
# decoder, so the script stays ASCII while the payload stays Chinese.
#
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\openagents\bench_agents.ps1
#   ... -Agents deepseek-hub -Prompts p1,p2 -Repeat 2 -TimeoutSec 300

param(
    [string[]]$Agents = @('deepseek-hub', 'opencode-hub'),
    [string]$Prompts = 'p1,p2,p3',
    [int]$TimeoutSec = 420,
    [int]$Repeat = 1,
    [int]$Port = 8470,
    [string]$WorkspaceId = '8166d7e0-1b20-4d85-b0e9-669e350b0163',
    [string]$Ledger = 'I:\AI\logs\usage.jsonl',
    [string]$PromptFile = '',
    [string]$OutFile = '',
    [switch]$SkipGuard
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $PromptFile) { $PromptFile = Join-Path $PSScriptRoot 'bench_prompts.json' }

$script:report = New-Object System.Collections.Generic.List[string]
function Say($s) { Write-Output $s; $script:report.Add([string]$s) }

# ---------- guard: never start an adapter while an install is rewriting node_modules ----------
# docs/161: a read failure while installing makes the adapter reinstall again -- a
# self-feeding loop that costs ~5 min and looks like a hang. Put the slot in order
# BEFORE sending, and the numbers below measure the task, not the repair.
if (-not $SkipGuard) {
    $guard = Join-Path $PSScriptRoot 'ensure_dsh_ready.ps1'
    if (Test-Path -LiteralPath $guard) {
        $g = & powershell -NoProfile -ExecutionPolicy Bypass -File $guard -Names ($Agents -join ',') 2>&1
        foreach ($line in $g) { Say ('guard: ' + [string]$line) }
        if ($LASTEXITCODE -ne 0) { Say ('guard exit=' + $LASTEXITCODE + ' -- continuing, expect slow or failed runs') }
    }

    # docs/162: a broken private home makes the adapter dispatch and then never reach
    # the gateway. heal_dsh.ps1 reads the two logs and resets it when it sees that shape,
    # so releasing the slot stops depending on somebody remembering to run the reset.
    $heal = Join-Path $PSScriptRoot 'heal_dsh.ps1'
    if (Test-Path -LiteralPath $heal) {
        $h = & powershell -NoProfile -ExecutionPolicy Bypass -File $heal -Auto 2>&1
        foreach ($line in $h) { Say ('heal: ' + [string]$line) }
        if ($LASTEXITCODE -ne 0) { Say ('heal exit=' + $LASTEXITCODE + ' -- continuing') }
    }

    # Keep our patch authoritative: the adapter rewrites it every run, and this
    # restores the repo overlay if the live copy drifted (docs/163).
    $re = Join-Path $PSScriptRoot 'reapply_dsh_patch.ps1'
    if (Test-Path -LiteralPath $re) {
        $r2 = & powershell -NoProfile -ExecutionPolicy Bypass -File $re 2>&1
        foreach ($line in $r2) { Say ('overlay: ' + [string]$line) }
        if ($LASTEXITCODE -ne 0) { Say ('overlay exit=' + $LASTEXITCODE + ' -- continuing') }
    }
}

# ---------- control plane ----------
$tokenPath = Join-Path $env:USERPROFILE '.openagents\control.token'
if (-not (Test-Path -LiteralPath $tokenPath)) { throw "control token missing: $tokenPath (is the control plane up?)" }
$token = ([IO.File]::ReadAllText($tokenPath)).Trim()
$base = "http://127.0.0.1:$Port"
$hdr = @{ Authorization = "Bearer $token" }

function Invoke-Json($method, $path, $bodyObj, $timeout) {
    $u = $base + $path
    if ($null -eq $bodyObj) {
        return Invoke-JsonGet $path $timeout
    }
    # PS 5.1 encodes a string body as ISO-8859-1 unless told otherwise: a Chinese
    # prompt arrives as "?????". Send the UTF-8 bytes explicitly.
    $json = $bodyObj | ConvertTo-Json -Compress
    $bytes = [Text.Encoding]::UTF8.GetBytes($json)
    return Invoke-RestMethod -Uri $u -Method $method -Headers $hdr `
        -ContentType 'application/json; charset=utf-8' -Body $bytes -TimeoutSec $timeout
}

# The read side has the mirrored problem: the control plane replies without a
# charset, so Invoke-RestMethod decodes as ISO-8859-1 and Chinese answers come
# back as mojibake (and reply_chars counts the wrong string). Read raw bytes.
function Invoke-JsonGet($path, $timeout) {
    $r = Invoke-WebRequest -Uri ($base + $path) -Headers $hdr -TimeoutSec $timeout -UseBasicParsing
    $txt = [Text.Encoding]::UTF8.GetString($r.RawContentStream.ToArray())
    return ($txt | ConvertFrom-Json)
}

$st = Invoke-Json 'Get' '/status' $null 15
Say ('control: coreReady=' + $st.coreReady + ' daemonPid=' + $st.daemonPid)

# ---------- prompts ----------
if (-not (Test-Path -LiteralPath $PromptFile)) { throw "prompt file missing: $PromptFile" }
$raw = [IO.File]::ReadAllText($PromptFile, [Text.Encoding]::UTF8)
$all = $raw | ConvertFrom-Json
$want = @($Prompts -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$set = @()
foreach ($w in $want) {
    $hit = $all | Where-Object { $_.id -eq $w } | Select-Object -First 1
    if ($hit) { $set += $hit } else { Say ('WARN: prompt id not found: ' + $w) }
}
if ($set.Count -eq 0) { throw 'no prompts resolved' }

# ---------- ledger helpers ----------
function Get-LedgerRows([datetime]$from, [datetime]$to) {
    $rows = @()
    if (-not (Test-Path -LiteralPath $Ledger)) { return $rows }
    foreach ($r in (Get-Content -LiteralPath $Ledger -Encoding UTF8)) {
        if (-not $r.Trim()) { continue }
        try {
            $o = $r | ConvertFrom-Json
            $ts = [datetime]::ParseExact([string]$o.ts, 'yyyy-MM-ddTHH:mm:ss', $null)
            if ($ts -ge $from -and $ts -le $to) { $rows += $o }
        } catch { }
    }
    return $rows
}

$clientPrefix = @{ 'deepseek-hub' = 'deepseek-harness/'; 'opencode-hub' = 'opencode/' }

# Claim the reply by "first message from this agent created after the send", not
# by echoing a stamp: prompts that say "output only one sentence" obey the
# instruction and drop the stamp, so a stamp match failed every such run.
function Wait-Reply($agent, [datetime]$sentAt, $timeoutSec) {
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 3
        try {
            $msgs = (Invoke-Json 'Get' ("/chat/messages?workspace=" + $WorkspaceId + '&limit=30') $null 15).messages
            foreach ($m in $msgs) {
                if ([string]$m.senderName -ne $agent) { continue }
                $at = [datetime]::Parse([string]$m.createdAt, $null, [Globalization.DateTimeStyles]::RoundtripKind).ToLocalTime()
                if ($at -gt $sentAt.AddSeconds(1)) {
                    $body = ([string]$m.content).Trim()
                    return @{ ok = $true; text = $body; at = $at }
                }
            }
        } catch { }
    }
    return @{ ok = $false; text = ''; at = (Get-Date) }
}

# ---------- run ----------
$results = @()
foreach ($rep in 1..$Repeat) {
    foreach ($a in $Agents) {
        if (-not $clientPrefix.ContainsKey($a)) { Say ('SKIP unknown agent: ' + $a); continue }
        foreach ($p in $set) {
            $stamp = 'bench-' + $a.Substring(0, 3) + '-' + $p.id + '-r' + $rep + '-' + (Get-Date -Format 'HHmmss')
            $content = ('[' + $stamp + '] ' + [string]$p.text)
            $sentAt = (Get-Date)
            $sendOk = $false
            # the adapter holds one slot per agent: a follow-up send can be refused
            # while the previous run is still finishing, so retry a few times.
            for ($try = 1; $try -le 3; $try++) {
                try {
                    $null = Invoke-Json 'Post' '/chat/send' @{ workspace = $WorkspaceId; content = $content; agent = $a } 60
                    $sendOk = $true
                    break
                } catch {
                    Say ('send retry ' + $try + ' ' + $a + ' ' + $p.id + ': ' + $_.Exception.Message)
                    Start-Sleep -Seconds 10
                }
            }
            if (-not $sendOk) { Say ('send FAIL ' + $a + ' ' + $p.id) }

            $row = [ordered]@{ agent = $a; prompt = $p.id; kind = $p.kind; repeat = $rep; sendOk = $sendOk }
            if ($sendOk) {
                $r = Wait-Reply $a $sentAt $TimeoutSec
                $row.ok = $r.ok
                $row.wall_s = [math]::Round((New-TimeSpan -Start $sentAt -End $r.at).TotalSeconds, 1)
                $row.reply_chars = $r.text.Length
                $row.reply_head = if ($r.text.Length -gt 120) { $r.text.Substring(0, 120) } else { $r.text }

                Start-Sleep -Seconds 2
                # bound the window at the reply timestamp: a timed-out run keeps
                # writing ledger rows, and those must not be credited to the next prompt
                $lrows = Get-LedgerRows $sentAt.AddSeconds(-2) ($r.at.AddSeconds(5))
                $mine = @($lrows | Where-Object { ([string]$_.client).StartsWith($clientPrefix[$a]) })
                $row.ledger_rows = $mine.Count
                if ($mine.Count -gt 0) {
                    $row.model = [string]$mine[-1].model
                    $row.route = [string]$mine[-1].route
                    $row.status = [string]$mine[-1].status
                    $row.prompt_tokens_sum = ($mine | Measure-Object -Property prompt_tokens -Sum).Sum
                    $row.prompt_tokens_max = ($mine | Measure-Object -Property prompt_tokens -Maximum).Maximum
                    $row.completion_tokens_sum = ($mine | Measure-Object -Property completion_tokens -Sum).Sum
                    $row.latency_ms_sum = ($mine | Measure-Object -Property latency_ms -Sum).Sum
                }
            } else { $row.ok = $false }
            $row.fail_kind = 'ok'
            if (-not $row.ok) {
                if (-not $sendOk) {
                    $row.fail_kind = 'send_refused'
                } else {
                    # "ok=False" used to be one number for three different diseases
                    # (docs/164): a lost reply with no socket, a reply that landed after
                    # the timeout, and a run the gateway kept answering 429. Re-scan the
                    # ledger from the send up to now and tell them apart.
                    $post = Get-LedgerRows $sentAt.AddSeconds(-2) ((Get-Date).AddSeconds(3))
                    $postMine = @($post | Where-Object { ([string]$_.client).StartsWith($clientPrefix[$a]) })
                    if ($postMine.Count -eq 0) {
                        $row.fail_kind = 'no_socket'
                    } elseif (@($postMine | Where-Object { [string]$_.status -eq '200' }).Count -eq 0) {
                        $row.fail_kind = 'gateway_429'
                    } else {
                        $row.fail_kind = 'late_reply'
                    }
                    $row.ledger_rows_post = $postMine.Count
                }
            }
            $results += [pscustomobject]$row

            $line = '{0,-13} {1,-3} r{2} ok={3} kind={11} wall={4}s chars={5} rows={6} ptok(max)={7} ctok={8} rt={9} st={10}' -f `
                $row.agent, $row.prompt, $row.repeat, $row.ok, $row.wall_s, $row.reply_chars,
                $row.ledger_rows, $row.prompt_tokens_max, $row.completion_tokens_sum, $row.route, $row.status, $row.fail_kind
            Say $line
        }
    }
}

# ---------- summary ----------
Say ''
Say '## summary'
Say '| agent | prompt | ok | fail_kind | wall_s | chars | ledger_rows | prompt_tokens_max | completion_sum | route | status | model |'
Say '|---|---|---|---|---|---|---|---|---|---|---|---|'
foreach ($r in $results) {
    Say ('| {0} | {1} | {2} | {3} | {4} | {5} | {6} | {7} | {8} | {9} | {10} | {11} |' -f `
        $r.agent, $r.prompt, $r.ok, $r.fail_kind, $r.wall_s, $r.reply_chars, $r.ledger_rows,
        $r.prompt_tokens_max, $r.completion_tokens_sum, $r.route, $r.status, $r.model)
}

Say ''
Say '## per-agent totals'
foreach ($a in $Agents) {
    $mine = @($results | Where-Object { $_.agent -eq $a -and $_.ok })
    if ($mine.Count -eq 0) { Say ($a + ': no successful runs'); continue }
    $wallAvg = [math]::Round((($mine | Measure-Object -Property wall_s -Average).Average), 1)
    $ptok = ($mine | Measure-Object -Property prompt_tokens_max -Maximum).Maximum
    $ctok = ($mine | Measure-Object -Property completion_tokens_sum -Sum).Sum
    Say ('{0}: ok={1}/{2} wallAvg={3}s maxPromptTokens={4} totalCompletion={5}' -f `
        $a, $mine.Count, @($results | Where-Object { $_.agent -eq $a }).Count, $wallAvg, $ptok, $ctok)
}

if (-not $OutFile) { $OutFile = 'I:\WindowsCache\Temp\bench_agents_' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '.md' }
[IO.File]::WriteAllLines($OutFile, $script:report, (New-Object Text.UTF8Encoding $false))
Write-Output ''
Write-Output ('report written to ' + $OutFile)
