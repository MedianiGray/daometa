# Read-only probe: does the Doubao desktop client expose any MCP or local-API hook?
#
# Purpose: before deciding whether the Doubao client can be pointed at 127.0.0.1:8400
# we need facts, not guesses. This script only reads files and enumerates
# processes/ports - it changes nothing.
#
# What it checks (each line of the report answers one question):
#   1. app version + manifest trusted origins   -> is 127.0.0.1/localhost whitelisted?
#   2. Preferences / Local State proxy keys     -> can a proxy be configured without patching?
#   3. MCP config files                         -> is there an mcpServers registry we can extend?
#   4. McpHelper process command line           -> what config does the helper actually load?
#   5. Doubao processes' listening ports        -> is there a local API we could redirect?
#   6. string counts inside Doubao.exe          -> are the knobs compiled into the launcher?
#
# ASCII-only on purpose: PowerShell 5.1 reads .ps1 as ANSI.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\openagents\probe_doubao_mcp.ps1
#   powershell -ExecutionPolicy Bypass -File tools\openagents\probe_doubao_mcp.ps1 -OutFile C:\tmp\doubao_probe.txt

param(
    [string]$AppDir = 'I:\Users\35342\AppData\Local\Doubao\app',
    [string]$UserData = 'C:\Users\35342\AppData\Local\Doubao\User Data',
    [string]$OutFile = ''
)

$ErrorActionPreference = 'Continue'
if (-not $OutFile) { $OutFile = Join-Path $env:TEMP ('doubao_probe_' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '.txt') }
$report = New-Object System.Collections.Generic.List[string]
function Say($s) { $report.Add($s); Write-Host $s }

Say ('# Doubao client hook probe  ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
Say ''

# 1. version + trusted origins
$mf = Join-Path $AppDir 'manifest.json'
if (Test-Path -LiteralPath $mf) {
    $txt = [IO.File]::ReadAllText($mf)
    $ver = [regex]::Match($txt, '"version"\s*:\s*"([^"]+)"')
    Say ('1. manifest version: ' + $(if ($ver.Success) { $ver.Groups[1].Value } else { 'unknown' }))
    $local = ([regex]::Matches($txt, '127\.0\.0\.1|localhost|loopback')).Count
    Say ('   trusted-origin hits for loopback: ' + $local + '  (0 = local hub cannot be a trusted origin)')
} else {
    Say ('1. manifest.json not found at ' + $mf)
}

# 2. proxy keys
foreach ($f in @('Preferences', 'Local State')) {
    $p = Join-Path $UserData $f
    if (Test-Path -LiteralPath $p) {
        $t = [IO.File]::ReadAllText($p)
        $hits = ([regex]::Matches($t, '"proxy"|"proxy-server"|"no-proxy"')).Count
        Say ("2. {0}: proxy-key hits = {1}" -f $f, $hits)
    } else { Say ("2. {0}: not found" -f $f) }
}

# 3. mcp config candidates
Say '3. MCP config candidates:'
$cands = @(
    (Join-Path $env:APPDATA 'Doubao'),
    (Join-Path $env:LOCALAPPDATA 'Doubao'),
    $UserData,
    (Join-Path $env:USERPROFILE '.doubao')
)
foreach ($d in $cands) {
    if (-not (Test-Path -LiteralPath $d)) { continue }
    $js = Get-ChildItem -LiteralPath $d -Recurse -Include '*.json' -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Length -lt 4MB } | Select-Object -First 200
    foreach ($j in $js) {
        $t = [IO.File]::ReadAllText($j.FullName)
        if ($t -match 'mcpServers|"mcp"') {
            Say ('   HIT ' + $j.FullName + ' (' + $j.Length + ' B)')
        }
    }
}
Say '   (no HIT lines above = no mcpServers registry found in those trees)'

# 4. helper process command lines
Say '4. Doubao processes:'
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -like 'Doubao*' -or $_.Name -like 'McpHelper*' } |
    ForEach-Object {
        $cl = [string]$_.CommandLine
        if ($cl.Length -gt 180) { $cl = $cl.Substring(0, 180) }
        Say ('   pid=' + $_.ProcessId + ' ' + $_.Name + ' :: ' + $cl)
    }

# 5. listening ports owned by those processes
$pids = (Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -like 'Doubao*' -or $_.Name -like 'McpHelper*' }).ProcessId
Say '5. listening ports owned by Doubao/McpHelper:'
$found = $false
foreach ($l in (Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue)) {
    if ($pids -contains $l.OwningProcess) {
        Say ('   ' + $l.LocalAddress + ':' + $l.LocalPort + ' pid=' + $l.OweningProcess)
        $found = $true
    }
}
if (-not $found) { Say '   none' }

# 6. launcher string counts
Say '6. Doubao.exe string counts:'
foreach ($needle in @('mcpServers', 'base_url', 'proxy-server', 'OPENAI', '127.0.0.1')) {
    $seen = 0
    try {
        $bytes = [IO.File]::ReadAllBytes((Join-Path $AppDir 'Doubao.exe'))
        $s = [Text.Encoding]::ASCII.GetString($bytes)
        $seen = ([regex]::Matches($s, [regex]::Escape($needle))).Count
    } catch { $seen = -1 }
    Say ("   {0,-14} {1}" -f $needle, $seen)
}
Say ''
Say ('report written to ' + $OutFile)
[IO.File]::WriteAllLines($OutFile, $report, (New-Object Text.UTF8Encoding $false))
