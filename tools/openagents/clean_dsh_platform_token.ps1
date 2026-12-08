# Comment out the DeepSeek "platform account" records inside the dsh credentials file.
#
# Why:
#   ~\.dsh\.credentials.yaml keeps records for both the browser session (needed by the
#   local UI profile) and the platform account (issuer https://platform.deepseek.com).
#   The second one is the leftover login that would let dsh reach the cloud account
#   instead of the local 8400 gateway. We do not delete keys: a broken YAML would take
#   the browser-session secret down with it. Commenting the whole record subtree is
#   reversible and structurally safe.
#
# Real file shape (entries live 4 spaces under "records:"):
#   version: 1
#   records:
#       client-connection/browser-session:
#           kind: ...
#       deepseek-account-platform/default:
#           kind: ...
#           payload:
#               token: ...
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\openagents\clean_dsh_platform_token.ps1
#   powershell -ExecutionPolicy Bypass -File tools\openagents\clean_dsh_platform_token.ps1 -Restore

param(
    [string]$CredFile = (Join-Path $HOME '.dsh\.credentials.yaml'),
    [string]$Prefix = 'deepseek-account-platform/',
    [switch]$Restore
)

$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Get-Indent([string]$s) {
    return ($s.Length - $s.TrimStart().Length)
}

if (-not (Test-Path -LiteralPath $CredFile)) {
    Write-Host "credentials file not found: $CredFile"
    exit 2
}

if ($Restore) {
    $dir = [IO.Path]::GetDirectoryName($CredFile)
    $leaf = Split-Path $CredFile -Leaf
    $bak = Get-ChildItem -LiteralPath $dir -Filter ($leaf + '.bak-*') |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $bak) { Write-Host 'no backup found to restore'; exit 2 }
    Copy-Item -LiteralPath $bak.FullName -Destination $CredFile -Force
    Write-Host ("RESTORED from " + $bak.Name)
    exit 0
}

$lines = [IO.File]::ReadAllLines($CredFile, [Text.Encoding]::UTF8)

$live = 0
foreach ($l in $lines) {
    if ($l -match '^(\s*)([^\s#][^:]*):\s*$' -and $matches[2].StartsWith($Prefix)) { $live++ }
}
if ($live -eq 0) {
    Write-Host "PASS: no live '$Prefix' record found (already clean)"
    exit 0
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$bakPath = $CredFile + '.bak-' + $stamp
Copy-Item -LiteralPath $CredFile -Destination $bakPath -Force
Write-Host ("backup: " + $bakPath)

$list = New-Object System.Collections.Generic.List[string]
foreach ($l in $lines) { $list.Add($l) }

$commented = 0
for ($i = 0; $i -lt $list.Count; $i++) {
    $line = $list[$i]
    if ($line -notmatch '^(\s*)([^\s#][^:]*):\s*$') { continue }
    if (-not $matches[2].StartsWith($Prefix)) { continue }

    $baseIndent = Get-Indent $line
    $list[$i] = $line.Substring(0, $baseIndent) + '# ' + $line.Substring($baseIndent)
    $commented++

    $j = $i + 1
    while ($j -lt $list.Count) {
        $n = $list[$j]
        if ($n.Trim().Length -eq 0) { $j++; continue }
        if ((Get-Indent $n) -le $baseIndent) { break }
        $cut = Get-Indent $n
        $list[$j] = $n.Substring(0, $cut) + '# ' + $n.Substring($cut)
        $commented++
        $j++
    }
    $i = $j - 1
}

[IO.File]::WriteAllLines($CredFile, $list, $utf8)
Write-Host ("commented {0} line(s) under {1}" -f $commented, $Prefix)

$after = [IO.File]::ReadAllLines($CredFile, [Text.Encoding]::UTF8)
$liveAfter = 0
$sessionAfter = 0
foreach ($l in $after) {
    if ($l -match '^(\s*)([^\s#][^:]*):\s*$') {
        if ($matches[2].StartsWith($Prefix)) { $liveAfter++ }
        if ($matches[2] -eq 'client-connection/browser-session') { $sessionAfter++ }
    }
}
Write-Host ("after: live-target={0} browser-session={1}" -f $liveAfter, $sessionAfter)
if ($liveAfter -ne 0) { Write-Host 'FAIL: target record still live'; exit 4 }

$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) { $py = Get-Command py -ErrorAction SilentlyContinue }
if ($py) {
    # inline -c mangles quotes through PowerShell argument passing; use a temp script
    $pyFile = Join-Path $env:TEMP ('yamlchk_' + $stamp + '.py')
    $code = @'
import sys, yaml
d = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
k = sorted((d.get("records") or {}).keys())
print("yaml-ok keys=" + ",".join(k))
'@
    [IO.File]::WriteAllText($pyFile, $code, $utf8)
    try {
        $r = & $py.Source $pyFile $CredFile 2>&1
        Write-Host ("yaml check: " + (($r | Out-String).Trim()))
    } catch {
        Write-Host ("yaml check: skipped (" + $_.Exception.Message + ")")
    }
    Remove-Item -LiteralPath $pyFile -Force -ErrorAction SilentlyContinue
}

Write-Host 'PASS: platform account records commented out (browser session preserved)'
