# probe_agent_versions.ps1
# Self-probed versions for the two local agent legs.
# The control plane reports health.version=null for opencode, so ask the binary instead.
# Exit: 0 both probes answered, 5 one or both failed.

$ErrorActionPreference = 'Continue'
$base = Join-Path $env:USERPROFILE '.openagents\runtimes'
$fail = 0

$dsh = Join-Path $base 'deepseek\node_modules\.bin\dsh.cmd'
if (Test-Path -LiteralPath $dsh -PathType Leaf) {
    $out = (& $dsh --version 2>&1 | Out-String).Trim()
    Write-Output ("deepseek : " + $(if ($LASTEXITCODE -eq 0) { $out } else { "FAIL rc=$LASTEXITCODE " + $out }))
    if ($LASTEXITCODE -ne 0) { $fail++ }
} else {
    Write-Output ("deepseek : MISSING $dsh")
    $fail++
}

$cands = @(
    (Join-Path $base 'opencode\node_modules\opencode-ai\bin\opencode.exe'),
    (Join-Path $base 'opencode\node_modules\opencode-windows-x64\bin\opencode.exe')
)
$oc = $null
foreach ($c in $cands) { if (Test-Path -LiteralPath $c -PathType Leaf) { $oc = $c; break } }
if ($oc) {
    $out = (& $oc --version 2>&1 | Out-String).Trim()
    Write-Output ("opencode : " + $(if ($LASTEXITCODE -eq 0) { $out } else { "FAIL rc=$LASTEXITCODE " + $out }))
    Write-Output ("binary   : " + $oc)
    if ($LASTEXITCODE -ne 0) { $fail++ }
} else {
    Write-Output 'opencode : MISSING binary'
    $fail++
}

if ($fail -gt 0) { exit 5 }
exit 0
