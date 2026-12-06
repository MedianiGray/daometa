# Install the pre-commit gate for docs audit.
# Usage: powershell -ExecutionPolicy Bypass -File tools\audit\install_hooks.ps1
# The hook lives in .git/hooks and does NOT travel with the repo: run this once per clone.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$hooks = Join-Path $root '.git\hooks'

if (-not (Test-Path $hooks)) {
    Write-Output "SKIP: no .git\hooks under $root (not a git clone?)"
    exit 1
}

$hook = Join-Path $hooks 'pre-commit'
$lines = @(
    '#!/bin/sh',
    '# docs audit gate: block commit on broken refs / duplicate ids / dead ledger paths.',
    '# Remove this file to bypass. Reinstall: tools/audit/install_hooks.ps1',
    'PY=python',
    'command -v python >/dev/null 2>&1 || PY=py',
    '"$PY" tools/audit/docs_audit.py --strict',
    'if [ $? -ne 0 ]; then',
    '  echo "[pre-commit] docs audit FAILED - fix the fatal items above, or commit with --no-verify"',
    '  exit 1',
    'fi',
    'exit 0'
)
# LF only, no BOM: git for Windows runs this through sh.
[IO.File]::WriteAllText($hook, ($lines -join "`n") + "`n", (New-Object Text.UTF8Encoding $false))

Write-Output "OK: installed $hook"
Write-Output "Test it: git commit --dry-run (or just commit; the hook prints the audit summary)"
