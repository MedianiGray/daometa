# Remove the DeepSeek platform account token from the Harness credentials file.
#
# Why: ~\.dsh\.credentials.yaml carries a `deepseek-account-platform:` block whose
# token was issued by https://platform.deepseek.com. That is a leftover "official
# lane" credential: nothing in the hub8400 path needs it (the provider sets a
# placeholder Authorization header itself), but leaving it means the harness can
# still silently reach the official platform on its own account and spend balance.
#
# How: the block is YAML, so instead of guessing at key surgery we comment the
# block out line by line. That is reversible, keeps the file parseable, and leaves
# `client-connection:` untouched.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\openagents\clean_dsh_platform_token.ps1
#   powershell -ExecutionPolicy Bypass -File tools\openagents\clean_dsh_platform_token.ps1 -Restore

param(
    [string]$CredFile = (Join-Path $HOME '.dsh\.credentials.yaml'),
    [string]$BlockKey = 'deepseek-account-platform:',
    [switch]$Restore
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $CredFile)) {
    Write-Host "FAIL: credentials file not found: $CredFile"
    exit 2
}

$dir = Split-Path -Parent $CredFile
$name = Split-Path -Leaf $CredFile

if ($Restore) {
    $baks = Get-ChildItem -LiteralPath $dir -Filter "$name.bak-*" | Sort-Object LastWriteTime -Descending
    if (-not $baks) { Write-Host 'FAIL: no backup to restore'; exit 3 }
    Copy-Item -LiteralPath $baks[0].FullName -Destination $CredFile -Force
    Write-Host "RESTORED from $($baks[0].Name)"
    exit 0
}

$text = [IO.File]::ReadAllText($CredFile)
$lines = $text -split "`n"

$inBlock = $false
$commented = 0
$out = New-Object System.Collections.Generic.List[string]

foreach ($line in $lines) {
    $raw = $line.TrimEnd("`r")
    $isTopLevel = ($raw -match '^[^ \t#][^:]*:') -or ($raw -match '^[A-Za-z0-9_.-]+:\s*$')

    if (-not $inBlock -and $raw -match ('^' + [regex]::Escape($BlockKey))) {
        $inBlock = $true
    }
    elseif ($inBlock -and $isTopLevel -and $raw.Trim() -ne '') {
        $inBlock = $false
    }

    if ($inBlock -and $raw.Trim() -ne '' -and $raw -notmatch '^[ \t]*#') {
        $out.Add('# ' + $raw)
        $commented++
    } else {
        $out.Add($raw)
    }
}

if ($commented -eq 0) {
    Write-Host "PASS: no live '$BlockKey' block found (already clean)"
    exit 0
}

$bak = Join-Path $dir ("$name.bak-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
Copy-Item -LiteralPath $CredFile -Destination $bak -Force
Write-Host "backup: $bak"

$joined = ($out -join "`r`n")
[IO.File]::WriteAllText($CredFile, $joined, (New-Object Text.UTF8Encoding $false))
Write-Host "commented $commented line(s) under $BlockKey"

# structural check when PyYAML is available
$py = Get-Command python -ErrorAction SilentlyContinue
if ($py) {
    $check = & $py.Source -c "import sys,yaml;d=yaml.safe_load(open(sys.argv[1],encoding='utf-8'));print('yaml-ok keys='+','.join(sorted(d.keys())) if isinstance(d,dict) else 'yaml-ok type='+type(d).__name__)" $CredFile 2>&1
    Write-Host ("yaml check: " + ($check -join ' '))
} else {
    Write-Host 'yaml check: python not found, skipped'
}

$live = Select-String -LiteralPath $CredFile -Pattern ('^' + [regex]::Escape($BlockKey)) -ErrorAction SilentlyContinue
if ($live) {
    Write-Host 'FAIL: platform block still live'
    exit 4
}

Write-Host 'PASS: platform token block commented out'
Write-Host 'Next: restart agent via start_openagents_control.ps1 -Restart, then POST /agents/start deepseek-hub'
exit 0
