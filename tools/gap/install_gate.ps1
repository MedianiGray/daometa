# 装闸门：本地提交前钩子 + 远端 CI（就地安装，不复制文件）
#
# 用法：先把本文件夹整体放进目标仓库（建议改名 tools/gap），然后在仓库根执行：
#   powershell -ExecutionPolicy Bypass -File tools\gap\install_gate.ps1 -WithCI
# 也可以显式指定仓库根：
#   powershell -ExecutionPolicy Bypass -File tools\gap\install_gate.ps1 -Repo D:\code\demo -WithCI
#
# 做三件事：
#   1. 算出本文件夹相对仓库根的路径（钩子与 CI 里用相对路径，换机器不用改）
#   2. 写 .git/hooks/pre-commit；若已有钩子，先改名 pre-commit.local，新钩子先跑它
#   3. -WithCI 时写 .github/workflows/gap-audit.yml
# 卸掉：删 .git/hooks/pre-commit（原钩子在 pre-commit.local），删 CI 文件即可。

param(
    [string]$Repo = "",
    [switch]$WithCI
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($Repo)) {
    # 从本文件夹往上找 .git，最多找 8 层；找不到就让用户用 -Repo 指定
    $probe = (Resolve-Path $PSScriptRoot).Path
    for ($i = 0; $i -lt 8; $i++) {
        if (Test-Path (Join-Path $probe ".git")) { break }
        $up = Split-Path -Parent $probe
        if ($up -eq $probe -or [string]::IsNullOrWhiteSpace($up)) { break }
        $probe = $up
    }
    $Repo = $probe
}
$repoPath = (Resolve-Path $Repo).Path
$toolPath = (Resolve-Path $PSScriptRoot).Path

if (-not (Test-Path (Join-Path $repoPath ".git"))) {
    Write-Output "STOP: $repoPath 不是 git 仓库根（找不到 .git）。把本文件夹放进仓库后，用 -Repo 指定仓库根。"
    exit 1
}

$rel = $toolPath.Substring($repoPath.Length).TrimStart('\', '/') -replace '\\', '/'
if ([string]::IsNullOrWhiteSpace($rel)) {
    $rel = "."
}
foreach ($f in @("gap_audit.py", "gap.config.json", "gap_ledger.md", "gap_allow.txt")) {
    if (-not (Test-Path (Join-Path $toolPath $f))) {
        Write-Output "STOP: 工具目录缺 $f"
        exit 1
    }
}
Write-Output "OK: 工具目录 $rel（相对仓库根）"

$hooks = Join-Path $repoPath ".git\hooks"
New-Item -ItemType Directory -Force -Path $hooks | Out-Null
$hook = Join-Path $hooks "pre-commit"
$local = Join-Path $hooks "pre-commit.local"

if ((Test-Path $hook) -and -not (Test-Path $local)) {
    Move-Item -LiteralPath $hook -Destination $local -Force
    Write-Output "OK: 原钩子已改名为 pre-commit.local（会先执行它）"
}

$pyRel = "$rel/gap_audit.py"
$cfgRel = "$rel/gap.config.json"
$lines = @(
    '#!/bin/sh',
    '# gap gate: one ledger, one exit. Installed by install_gate.ps1. Delete this file to bypass.',
    'PY=""',
    'for c in python python3 py; do',
    '  if command -v "$c" >/dev/null 2>&1 && "$c" -c "print(1)" >/dev/null 2>&1; then PY="$c"; break; fi',
    'done',
    'if [ -z "$PY" ]; then',
    '  echo "[pre-commit] no working python, gap gate skipped"',
    '  exit 0',
    'fi',
    'if [ -x .git/hooks/pre-commit.local ]; then',
    '  .git/hooks/pre-commit.local || { echo "[pre-commit] previous hook FAILED"; exit 1; }',
    'fi',
    ('"$PY" ' + $pyRel + ' --config ' + $cfgRel + ' --strict || {'),
    '  echo "[pre-commit] gap gate FAILED: every gap must live in the ledger; fix the items above"',
    '  exit 1',
    '}',
    'exit 0'
)
[IO.File]::WriteAllText($hook, ($lines -join "`n") + "`n", (New-Object Text.UTF8Encoding $false))
Write-Output "OK: 钩子已写入 $hook"

if ($WithCI) {
    $wfDir = Join-Path $repoPath ".github\workflows"
    New-Item -ItemType Directory -Force -Path $wfDir | Out-Null
    $wf = Join-Path $wfDir "gap-audit.yml"
    if (Test-Path $wf) {
        Copy-Item -LiteralPath $wf -Destination "$wf.bak" -Force
        Write-Output "OK: 原有 gap-audit.yml 已备份为 gap-audit.yml.bak"
    }
    $yml = @(
        'name: gap-audit',
        '',
        'on:',
        '  push:',
        '    branches: [main]',
        '  pull_request:',
        '  workflow_dispatch:',
        '',
        'jobs:',
        '  gap:',
        '    runs-on: ubuntu-latest',
        '    steps:',
        '      - uses: actions/checkout@v4',
        '      - uses: actions/setup-python@v5',
        '        with:',
        '          python-version: "3.12"',
        '      - name: gap ledger gate',
        ('        run: python ' + $pyRel + ' --config ' + $cfgRel + ' --strict'),
        ''
    )
    [IO.File]::WriteAllText($wf, ($yml -join "`n"), (New-Object Text.UTF8Encoding $false))
    Write-Output "OK: 远端 CI 已写入 $wf（分支名默认 main，按需改）"
}

Write-Output ""
Write-Output ("验证：python " + $pyRel + " --config " + $cfgRel + " --strict")
Write-Output "卸掉：删 .git/hooks/pre-commit（原钩子在 pre-commit.local）"
