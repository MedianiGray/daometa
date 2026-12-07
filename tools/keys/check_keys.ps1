# Check whether cloud routes are usable, and optionally run one live call.
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\keys\check_keys.ps1
#   powershell -ExecutionPolicy Bypass -File tools\keys\check_keys.ps1 -Live ark
# NOTE: keep this file pure ASCII. PS 5.1 decodes BOM-less UTF-8 as ANSI(936),
# and a stray non-ASCII quote breaks the whole script.

param(
    [string]$Live = "",
    [string]$Hub = "http://127.0.0.1:8400",
    [string]$KeysFile = "I:\AI\config\keys.env"
)

$ErrorActionPreference = "Stop"

function Line($t) { Write-Host $t }

Line "== hub =="
try {
    $h = Invoke-RestMethod "$Hub/healthz" -TimeoutSec 5
    Line ("hub: ok=" + $h.ok)
} catch {
    Line ("hub: UNREACHABLE -> " + $_.Exception.Message)
    exit 2
}

Line ""
Line "== keys.env =="
if (Test-Path $KeysFile) {
    $raw = Get-Content $KeysFile -Encoding UTF8 -ErrorAction SilentlyContinue
    $set = 0; $blank = 0
    foreach ($l in $raw) {
        $t = $l.Trim()
        if ($t -eq "" -or $t.StartsWith("#")) { continue }
        $k = ($t -split "=")[0].Trim()
        $v = ($t -split "=", 2)[1]
        if ([string]::IsNullOrWhiteSpace($v)) { $blank++; Line ("  [blank] " + $k) }
        else { $set++; Line ("  [set]   " + $k + " len=" + $v.Trim().Length) }
    }
    Line ("keys.env: set=" + $set + " blank=" + $blank)
} else {
    Line ("keys.env: MISSING at " + $KeysFile)
}

Line ""
Line "== routes =="
$r = Invoke-RestMethod "$Hub/api/routes" -TimeoutSec 8
foreach ($x in $r.routes) {
    $flag = if ($x.hasKey) { "key-ok" } else { "no-key" }
    $last = if ($x.lastStatus) { "last=" + $x.lastStatus } else { "last=-" }
    Line ("  " + $x.name.PadRight(6) + " kind=" + $x.kind.PadRight(6) + " " + $flag + " " + $last + " model=" + $x.model)
}
Line ("current=" + $r.current + " auto=" + $r.auto)

if ($Live -ne "") {
    Line ""
    Line ("== live call via " + $Live + " ==")
    $body = @{
        model    = $Live
        messages = @(@{ role = "user"; content = "ping, answer with one word" })
        max_tokens = 16
    } | ConvertTo-Json -Depth 5
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        $resp = Invoke-RestMethod "$Hub/v1/chat/completions" -Method Post -ContentType "application/json" -Body $body -TimeoutSec 120
        $sw.Stop()
        $txt = $resp.choices[0].message.content
        Line ("STATUS=200 MS=" + $sw.ElapsedMilliseconds)
        Line ("TEXT=" + $txt)
        Line ("FALLBACK=" + $resp.'x-hub-fallback')
    } catch {
        $sw.Stop()
        Line ("FAILED MS=" + $sw.ElapsedMilliseconds + " -> " + $_.Exception.Message)
        exit 3
    }
}

Line ""
Line "done"
