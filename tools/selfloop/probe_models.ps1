# RULES v1.8.1
# probe_models.ps1 - send the same prompt to several routes through 8400 and print a comparable table.
# Purpose: judge model quality, not just reachability.
#
# Two pitfalls this script is built around, both observed on this machine:
#  1) The hub logs the route's CONFIG model name, not the id the client asked for
#     (ark/doubao-seed-2-1-... arrives in the ledger as doubao-seed-2-1-...). So ledger rows are
#     aligned to arms by ORDER, never by name; a name lookup silently reports "no ledger row".
#  2) Upstreams disagree on parameters. Moonshot answers only temperature 0.6 and rejects 0 with
#     HTTP 400 "invalid temperature: only 0.6 is allowed for this model". So temperature is not
#     sent unless asked, and a rejection that names temperature triggers one retry at 0.6.
#
# ASCII only, PowerShell 5.1 compatible.
#   powershell -File probe_models.ps1 -PromptFile prompt.txt
#   powershell -File probe_models.ps1 -PromptFile prompt.txt -Models 'ark/doubao-seed-2-1-turbo-260628','glm/glm-5.4'

param(
    [Parameter(Mandatory = $true)][string]$PromptFile,
    [string[]]$Models,
    [string]$Hub = 'http://127.0.0.1:8400/v1',
    [string]$UsageLog = 'I:\AI\logs\usage.jsonl',
    [int]$MaxTokens = 700,
    [int]$RandomPicks = 2,
    [string]$Temperature
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path $PromptFile)) { throw ('missing prompt file: ' + $PromptFile) }
$prompt = [IO.File]::ReadAllText((Resolve-Path $PromptFile), (New-Object Text.UTF8Encoding $false)).Trim()

# Default arm set: the ark doubao model plus N random cloud routes. local/gpu/both are excluded
# because they are all the same bundled 1.5B model - sampling them proves nothing new.
if (-not $Models) {
    $all = (Invoke-RestMethod -Uri ($Hub + '/models') -TimeoutSec 120).data
    $cand = @($all | Where-Object {
        $_.owned_by -notin @('local', 'gpu', 'both') -and
        $_.id -notmatch '^local/' -and $_.id -notmatch '^gpu/' -and $_.id -notmatch '^both/'
    } | ForEach-Object { $_.id })
    $picked = @($cand | Get-Random -Count $RandomPicks)
    $Models = @('ark/doubao-seed-2-1-turbo-260628') + $picked
    Write-Output ('[pick]  random routes: ' + ($picked -join ', '))
}

$ledgerBefore = 0
if (Test-Path $UsageLog) { $ledgerBefore = @(Get-Content $UsageLog -Encoding UTF8).Count }

function BuildBody([string]$m, [string]$t) {
    $h = @{
        model      = $m
        messages   = @(@{ role = 'user'; content = $script:prompt })
        max_tokens = $MaxTokens
        stream     = $false
    }
    if ($t) { $h.temperature = [double]$t }
    return ($h | ConvertTo-Json -Depth 6 -Compress)
}

$rows = @()
foreach ($m in $Models) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $resp = $null; $err = $null; $note = ''
    $body = BuildBody $m $Temperature
    try {
        $resp = Invoke-RestMethod -Method Post -Uri ($Hub + '/chat/completions') -Body $body -ContentType 'application/json; charset=utf-8' -TimeoutSec 180
    } catch {
        $err = $_.Exception.Message
        if ($_.ErrorDetails -and $_.ErrorDetails.Message -match 'temperature') {
            $note = 'retried at temperature 0.6'
            $body = BuildBody $m '0.6'
            try {
                $resp = Invoke-RestMethod -Method Post -Uri ($Hub + '/chat/completions') -Body $body -ContentType 'application/json; charset=utf-8' -TimeoutSec 180
                $err = $null
            } catch {
                $err = $_.Exception.Message
            }
        }
    }
    $sw.Stop()
    $ms = [int]$sw.ElapsedMilliseconds

    $text = ''; $pt = 0; $ct = 0
    if ($resp) {
        $text = [string]$resp.choices[0].message.content
        if ($resp.usage) { $pt = $resp.usage.prompt_tokens; $ct = $resp.usage.completion_tokens }
    }
    $rows += [pscustomobject]@{
        model = $m; ms = $ms; pt = $pt; ct = $ct; chars = $text.Length; err = $err; note = $note; text = $text
    }
}

# ledger rows, aligned by order
$new = @()
if (Test-Path $UsageLog) {
    $all = @(Get-Content $UsageLog -Encoding UTF8)
    if ($all.Count -gt $ledgerBefore) { $new = $all[$ledgerBefore..($all.Count - 1)] }
}

Write-Output ''
Write-Output 'model | ms | prompt_tok | comp_tok | chars | ledger route/status'
Write-Output '----- | -- | ---------- | -------- | ----- | ----------------------'
for ($i = 0; $i -lt $rows.Count; $i++) {
    $r = $rows[$i]
    $lk = '(no ledger row)'
    if ($i -lt $new.Count) {
        $j = $new[$i] | ConvertFrom-Json
        $lk = [string]$j.route + '/' + [string]$j.status
    }
    Write-Output ($r.model + ' | ' + $r.ms + ' | ' + $r.pt + ' | ' + $r.ct + ' | ' + $r.chars + ' | ' + $lk)
}
Write-Output ('[ledger] new rows = ' + $new.Count + ', arms = ' + $rows.Count)

Write-Output ''
foreach ($r in $rows) {
    Write-Output ('=== ' + $r.model + ' ===')
    if ($r.note) { Write-Output ('  note: ' + $r.note) }
    if ($r.err) { Write-Output ('  ERROR: ' + $r.err) } else { Write-Output ('  ' + ($r.text -replace "`r`n", "`n")) }
    Write-Output ''
}
