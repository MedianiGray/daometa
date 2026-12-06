# 一键跑三套体检 + 通用版自测，报告写 tools/audit/out/audit.txt（UTF-8 无 BOM）。
# 用法：powershell -ExecutionPolicy Bypass -File tools\audit\run_audits.ps1 [-Quiet]
# 退出码：任一检查失败即 1；全过 0。
param([switch]$Quiet)

$ErrorActionPreference = 'Continue'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location $repo

$blocks = New-Object System.Collections.ArrayList
$fail = @()

function Invoke-Check([string]$name, [string]$exe, [string[]]$argv) {
    $out = & $exe @argv 2>&1 | Out-String
    $code = $LASTEXITCODE
    [void]$blocks.Add("===== $name (exit=$code) =====")
    [void]$blocks.Add($out.TrimEnd())
    [void]$blocks.Add('')
    if ($code -ne 0) { $script:fail += $name }
    return $out
}

$d = Invoke-Check 'docs_audit --strict' 'python' @('tools\audit\docs_audit.py', '--strict')
$g = Invoke-Check 'gap_audit --strict' 'python' @('tools\audit\gap_audit.py', '--strict')
$c = Invoke-Check 'claim_audit --log' 'python' @('tools\audit\claim_audit.py', '--log')
$s = Invoke-Check 'gap selftest' 'python' @('tools\gap\selftest.py')

$report = ($blocks -join "`r`n")
$outPath = Join-Path $repo 'tools\audit\out\audit.txt'
[IO.File]::WriteAllText($outPath, $report, (New-Object Text.UTF8Encoding($false)))

if (-not $Quiet) {
    Write-Output '--- docs_audit ---'
    $d -split "`n" | Select-Object -Last 12 | ForEach-Object { $_.TrimEnd() }
    Write-Output '--- gap_audit ---'
    $g -split "`n" | ForEach-Object { $_.TrimEnd() }
    Write-Output '--- claim_audit ---'
    $c -split "`n" | Select-Object -Last 5 | ForEach-Object { $_.TrimEnd() }
    Write-Output '--- selftest ---'
    $s -split "`n" | Select-Object -Last 2 | ForEach-Object { $_.TrimEnd() }
}

Write-Output ("report -> " + $outPath)
if ($fail.Count -gt 0) {
    Write-Output ("FAIL: " + ($fail -join ', '))
    exit 1
}
Write-Output 'ALL PASS'
exit 0
