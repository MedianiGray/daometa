# check_harness.ps1 - one-shot health check for the DeepSeek Harness <-> hub 8400 retrofit.
# KEEP PURE ASCII. PowerShell 5.1: no ternary operator, no ??.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File check_harness.ps1
#
# Checks, in order:
#   1. hub 8400 listening on loopback
#   2. live home patch exists and is byte-identical to the repo copy
#   3. the composed config (dsh --dump-config) really carries provider hub8400
#   4. agent-default-model points at hub8400
#   5. the usage ledger has a deepseek-harness entry (proof of a real call)
#   6. process / window state of the desktop shell
# Exit code 0 = all pass, 1 = at least one fail.

$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$repoPatch = Join-Path $PSScriptRoot 'cordis.patch.yml'
$homePatch = Join-Path $env:USERPROFILE '.dsh\cordis.patch.yml'
$exe = 'I:\Users\35342\AppData\Local\Programs\DeepSeek Harness\DeepSeek Harness.exe'
$cli = 'I:\Users\35342\AppData\Local\Programs\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd'
$ledger = 'I:\AI\logs\usage.jsonl'

$fail = 0
function Say([string]$tag, [string]$msg) {
    Write-Output ("[" + $tag + "] " + $msg)
}

# 1. hub listening
$listen = Get-NetTCPConnection -LocalPort 8400 -State Listen -ErrorAction SilentlyContinue
if ($listen) {
    Say 'ok' ('hub 8400 listening pid=' + $listen[0].OwningProcess)
} else {
    Say 'fail' 'hub 8400 not listening - run I:\AI\tokenhub\hub.ps1 up'
    $fail = $fail + 1
}

# 2. patch parity
if (-not (Test-Path $homePatch)) {
    Say 'fail' ('missing home patch: ' + $homePatch + ' - run install_patch.ps1')
    $fail = $fail + 1
} elseif (-not (Test-Path $repoPatch)) {
    Say 'warn' ('repo copy missing: ' + $repoPatch)
} else {
    $h1 = (Get-FileHash $homePatch -Algorithm SHA256).Hash
    $h2 = (Get-FileHash $repoPatch -Algorithm SHA256).Hash
    if ($h1 -eq $h2) {
        Say 'ok' ('patch in sync sha256=' + $h1.Substring(0, 12))
    } else {
        Say 'fail' ('patch drift: live=' + $h1.Substring(0, 12) + ' repo=' + $h2.Substring(0, 12))
        $fail = $fail + 1
    }
}

# 3/4. composed config
if (-not (Test-Path $cli)) {
    Say 'fail' ('missing cli: ' + $cli)
    $fail = $fail + 1
} else {
    $dumpFile = Join-Path $env:TEMP 'check_harness_dump.txt'
    $null = & $cli --profile headless --dump-config 2>&1 | Out-File -FilePath $dumpFile -Encoding UTF8
    $dump = Get-Content $dumpFile -Raw -ErrorAction SilentlyContinue
    if ($dump -match 'hub8400') {
        Say 'ok' 'composed config carries provider hub8400'
    } else {
        Say 'fail' 'provider hub8400 absent from composed config'
        $fail = $fail + 1
    }
    $models = ([regex]::Matches($dump, 'ark/|pro/|ds/|kimi/|glm/|local/')).Count
    Say 'info' ('route-prefixed model ids seen in dump: ' + $models)
    if ($dump -match 'agent-default-model[\s\S]{0,200}?hub8400') {
        Say 'ok' 'agent-default-model -> hub8400'
    } else {
        Say 'warn' 'agent-default-model override not visible near its id'
    }
}

# 5. ledger
if (Test-Path $ledger) {
    $hit = Get-Content $ledger -Tail 400 -Encoding UTF8 | Where-Object { $_ -match 'deepseek-harness' } | Select-Object -Last 1
    if ($hit) {
        $o = $hit | ConvertFrom-Json
        Say 'ok' ('last harness call ' + $o.ts + ' route=' + $o.route + ' model=' + $o.model + ' tok=' + $o.total_tokens)
    } else {
        Say 'warn' 'no deepseek-harness entry in the last 400 ledger lines'
    }
} else {
    Say 'fail' ('missing ledger: ' + $ledger)
    $fail = $fail + 1
}

# 6. desktop shell
$p = Get-Process -Name 'DeepSeek Harness' -ErrorAction SilentlyContinue
if ($p) {
    $withWin = @($p | Where-Object { $_.MainWindowHandle -ne 0 }).Count
    Say 'ok' ('desktop shell running procs=' + $p.Count + ' with-window=' + $withWin + ' memMB=' + [int](($p | Measure-Object WorkingSet64 -Sum).Sum / 1MB))
    if ($withWin -eq 0) {
        Say 'warn' 'no window handle - run focus_harness.ps1'
    }
} else {
    Say 'info' 'desktop shell not running (start_harness.cmd launches it)'
}

if ($fail -eq 0) {
    Say 'PASS' 'harness retrofit healthy'
    exit 0
}
Say 'FAIL' ($fail.ToString() + ' check(s) failed')
exit 1
