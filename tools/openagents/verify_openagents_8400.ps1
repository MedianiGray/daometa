# verify_openagents_8400.ps1 - prove the OpenAgents local deepseek leg really goes through the local hub.
# Step 1: ask the installed launcher core to build the same private dsh patch it would build for an agent.
# Step 2: run that patch with dsh headless against 8400 and print the reply.
# Step 3: read the hub ledger and show the newest deepseek-harness entries.
# ASCII only, PowerShell 5.1 compatible. No admin needed.

param(
    [string]$Prompt = 'Reply with one short sentence: which model are you?',
    [string]$Model = 'ark/doubao-seed-2-1-turbo-260628',
    [string]$BaseUrl = 'http://127.0.0.1:8400/v1',
    [string]$UsageLog = 'I:\AI\logs\usage.jsonl'
)

$ErrorActionPreference = 'Stop'
$oa = Join-Path $env:USERPROFILE '.openagents'
$bin = Join-Path $oa 'runtimes\deepseek\node_modules\@deepseek-ai\dsh\lib\bin.js'
$work = Join-Path $oa 'dshprobe'
$homeDir = Join-Path $work 'home'
$patch = Join-Path $work 'hub8400.patch.yml'
$tmpJs = Join-Path $env:TEMP 'oa_verify_patchgen.js'

# node.exe is not always present inside ~/.openagents (the launcher itself may run on a
# bundled runtime), so resolve a usable node instead of assuming one path. Selection is by
# capability, not by path: too old a node makes dsh exit 0 silently with no output at all.
# Observed: node 22.12.0 -> silent no-op; node 22.23.2 -> works.
$candidates = @(
    'I:\AI\runtimes\node\node.exe',
    (Join-Path $oa 'nodejs\node.exe'),
    'I:\ProgramFiles\Nodejs\node.exe',
    'I:\ProgramFiles\_Tools\nodejs\node.exe'
)
$node = $null
foreach ($c in $candidates) {
    if ($node) { continue }
    if (-not (Test-Path $c)) { continue }
    $probe = (& $c $bin '--version' 2>&1 | Out-String).Trim()
    if ($probe -match '^0\.') { $node = $c }
}
if (-not $node) {
    $w = & cmd /c 'where node 2>nul'
    if ($LASTEXITCODE -eq 0 -and $w) {
        foreach ($c in $w) {
            $c = $c.Trim()
            if (-not (Test-Path $c)) { continue }
            $probe = (& $c $bin '--version' 2>&1 | Out-String).Trim()
            if ($probe -match '^0\.') { $node = $c; break }
        }
    }
}
if (-not $node) { throw 'no working node found (every candidate fails to run dsh --version; node too old?)' }

if (-not (Test-Path $bin)) { throw ('missing: ' + $bin) }
$nodeVer = (& $node '--version' 2>&1 | Out-String).Trim()
$dshVer = (& $node $bin '--version' 2>&1 | Out-String).Trim()
Write-Output ('[env]  node=' + $node + ' (' + $nodeVer + ') dsh=' + $dshVer)

# hub must answer before anything else matters
try {
    $r = Invoke-WebRequest -Uri ($BaseUrl + '/models') -TimeoutSec 15 -UseBasicParsing
    Write-Output ('[ok]   hub ' + $BaseUrl + '/models -> ' + $r.StatusCode)
} catch {
    throw ('hub not answering: ' + $_.Exception.Message)
}

New-Item -ItemType Directory -Force $work | Out-Null
New-Item -ItemType Directory -Force $homeDir | Out-Null

# --- step 1: let the launcher build its own patch ---
$js = @'
const path = require("path");
const os = require("os");
const fs = require("fs");
const core = path.join(os.homedir(), ".openagents", "nodejs", "node_modules", "@openagents-org", "agent-launcher");
const rt = require(path.join(core, "src", "adapters", "deepseek-runtime.js"));
const model = process.argv[2];
const base = process.argv[3];
const out = process.argv[4];
const res = rt.buildPrivatePatch({ model: model, provider: "deepseek", permissionMode: "workspace-write", gatewayBaseUrl: base });
const text = typeof res === "string" ? res : res.text;
fs.writeFileSync(out, text, "utf8");
console.log("patch bytes=" + text.length + " endpoint=" + rt.classifyDshEndpoint(base));
'@
[IO.File]::WriteAllText($tmpJs, $js, (New-Object Text.UTF8Encoding $false))

$gen = & $node $tmpJs $Model $BaseUrl $patch 2>&1 | Out-String
Write-Output ('[gen]  ' + $gen.Trim())
if (-not (Test-Path $patch)) { throw 'patch not generated' }

# --- step 2: real request through dsh headless ---
$env:DSH_HOME = $homeDir
$env:DEEPSEEK_API_KEY = 'hub-local-8400'
$env:DEEPSEEK_BASE_URL = $BaseUrl
$env:DEEPSEEK_MODEL = $Model

$before = @()
if (Test-Path $UsageLog) { $before = @(Get-Content $UsageLog -Encoding UTF8) }

Push-Location $work
$reply = & $node $bin headless --patch $patch $Prompt 2>&1 | Out-String
$code = $LASTEXITCODE
Pop-Location

Write-Output ('[dsh]  exit=' + $code)
Write-Output '[reply]'
Write-Output $reply.Trim()

# --- step 3: ledger ---
if (Test-Path $UsageLog) {
    $after = @(Get-Content $UsageLog -Encoding UTF8)
    $new = $after.Count - $before.Count
    Write-Output ('[ledger] new lines=' + $new)
    $hits = @($after | Where-Object { $_ -match 'deepseek-harness' } | Select-Object -Last 3)
    foreach ($h in $hits) { Write-Output ('  ' + $h) }
    if ($hits.Count -eq 0) { Write-Output '  (no deepseek-harness entries yet)' }
} else {
    Write-Output ('[ledger] not found: ' + $UsageLog)
}

if ($code -ne 0) { exit $code }
