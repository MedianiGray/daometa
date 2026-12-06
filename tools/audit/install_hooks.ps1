# Install the pre-commit gate for docs audit.
# Usage: powershell -ExecutionPolicy Bypass -File tools\audit\install_hooks.ps1
# The hook lives in .git/hooks and does NOT travel with the repo: run this once per clone.
# Remove .git\hooks\pre-commit to bypass it.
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
    '# docs audit gate: block commit on broken refs / duplicate ids / dead ledger paths / gap ledger drift.',
    '# Installed by tools/audit/install_hooks.ps1. Delete this file to bypass.',
    'PY=""',
    'for c in python python3 py; do',
    '  if command -v "$c" >/dev/null 2>&1 && "$c" -c "print(1)" >/dev/null 2>&1; then PY="$c"; break; fi',
    'done',
    'if [ -z "$PY" ]; then',
    '  echo "[pre-commit] no working python, docs audit skipped"',
    '  exit 0',
    'fi',
    '"$PY" tools/audit/docs_audit.py --strict',
    'if [ $? -ne 0 ]; then',
    '  echo "[pre-commit] docs audit FAILED: fix the fatal items above, or run git commit --no-verify"',
    '  exit 1',
    'fi',
    '"$PY" tools/audit/gap_audit.py --strict',
    'if [ $? -ne 0 ]; then',
    '  echo "[pre-commit] gap audit FAILED: docs/121 must be the single exit for every gap; fix the items above"',
    '  exit 1',
    'fi',
    'exit 0'
)
# LF only, no BOM: git for Windows runs this through its own sh.exe.
[IO.File]::WriteAllText($hook, ($lines -join "`n") + "`n", (New-Object Text.UTF8Encoding $false))

Write-Output "OK: installed $hook"
Write-Output "Verify: git commit --allow-empty -m probe  (then git reset --soft HEAD~1)"
