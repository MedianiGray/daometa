# Install the pre-commit gate for docs audit.
# Usage: powershell -ExecutionPolicy Bypass -File tools\audit\install_hooks.ps1
# Canonical hook body: tools\audit\hooks\pre-commit (versioned, travels with the repo).
# This script only copies it into .git\hooks\pre-commit, because git does not version .git\hooks.
# Remove .git\hooks\pre-commit to bypass the gate.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$hooks = Join-Path $root '.git\hooks'
$src = Join-Path $root 'tools\audit\hooks\pre-commit'

if (-not (Test-Path $hooks)) {
    Write-Output "SKIP: no .git\hooks under $root (not a git clone?)"
    exit 1
}
if (-not (Test-Path $src)) {
    Write-Output "STOP: canonical hook missing: $src"
    exit 1
}

$hook = Join-Path $hooks 'pre-commit'
# Copy bytes verbatim: the file is LF-only, no BOM, run by git's own sh.exe.
$bytes = [IO.File]::ReadAllBytes($src)
[IO.File]::WriteAllBytes($hook, $bytes)

Write-Output "OK: installed $hook ($($bytes.Length) bytes, from tools\audit\hooks\pre-commit)"
Write-Output "Verify: git commit --allow-empty -m probe  (then git reset --soft HEAD~1)"
