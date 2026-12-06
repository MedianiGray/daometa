param(
    [Parameter(Mandatory = $true)][string]$Bundle,
    [switch]$KeepTemp
)

# 离线包恢复验收：克隆到临时目录，按同名摘要核对数字，再跑三套体检与通用版自测。
# 判据不是“能打开”，是“数字对得上 + 体检仍绿”。
# 用法：powershell -ExecutionPolicy Bypass -File tools\maintenance\verify_bundle.ps1 -Bundle <path.bundle>

$ErrorActionPreference = 'Continue'

if (-not (Test-Path -LiteralPath $Bundle)) {
    Write-Output "STOP: 包不存在 $Bundle"
    exit 1
}
$bundlePath = (Resolve-Path -LiteralPath $Bundle).Path
$txtPath = [IO.Path]::ChangeExtension($bundlePath, ".txt")
$fail = @()

# 1) 摘要与哈希
$exp = @{}
if (Test-Path -LiteralPath $txtPath) {
    foreach ($line in Get-Content -LiteralPath $txtPath -Encoding UTF8) {
        if ($line -match '^([^：]+)：(.+)$') { $exp[$matches[1].Trim()] = $matches[2].Trim() }
    }
    $actualSha = (Get-FileHash -LiteralPath $bundlePath -Algorithm SHA256).Hash
    if ($exp.ContainsKey('SHA256')) {
        if ($exp['SHA256'] -ne $actualSha) { $fail += "SHA256 不符：包 $actualSha / 摘要 $($exp['SHA256'])" }
        else { Write-Output "OK  SHA256 $($actualSha.Substring(0,16))… 与摘要一致" }
    } else {
        Write-Output "WARN 摘要里没有 SHA256（旧包），跳过哈希比对"
    }
} else {
    Write-Output "WARN 找不到同名摘要 $txtPath，只做包内自检与体检"
}

# 2) 包自检
$verify = (git bundle verify "$bundlePath" 2>&1 | Out-String)
if ($LASTEXITCODE -ne 0 -or $verify -notmatch 'is okay') {
    Write-Output "STOP: git bundle verify 失败"
    Write-Output $verify
    exit 1
}
Write-Output "OK  git bundle verify"

# 3) 克隆
$temp = Join-Path $env:TEMP ("verify_" + (Get-Date -Format 'yyyyMMddHHmmss'))
git clone -q "$bundlePath" "$temp" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $temp '.git'))) {
    Write-Output "STOP: 克隆失败（$temp）"
    exit 1
}

Push-Location $temp
try {
    $head = (git rev-parse HEAD).Trim()
    $branch = (git rev-parse --abbrev-ref HEAD).Trim()
    $commits = (git rev-list --count HEAD).Trim()
    $files = @(git ls-tree -r --name-only HEAD).Count

    Write-Output "OK  克隆成功：$commits 提交 / $files 文件 / HEAD $($head.Substring(0,7)) / 分支 $branch"

    if ($exp.ContainsKey('HEAD') -and $exp['HEAD'] -ne $head) { $fail += "HEAD 不符：包 $($head.Substring(0,7)) / 摘要 $($exp['HEAD'].Substring(0,7))" }
    if ($exp.ContainsKey('提交数') -and $exp['提交数'] -ne $commits) { $fail += "提交数不符：包 $commits / 摘要 $($exp['提交数'])" }
    if ($exp.ContainsKey('跟踪文件') -and $exp['跟踪文件'] -ne "$files") { $fail += "文件数不符：包 $files / 摘要 $($exp['跟踪文件'])" }

    # 4) 关键文件在位
    $key = @(
        'docs/121-缺口台账.md',
        'docs/122-副本与恢复.md',
        'tools/audit/docs_audit.py',
        'tools/audit/gap_audit.py',
        'tools/audit/hooks/pre-commit',
        'tools/gap/gap_audit.py',
        'tools/gap/selftest.py',
        'tools/maintenance/make_bundle.ps1',
        'tools/maintenance/verify_bundle.ps1'
    )
    foreach ($k in $key) {
        if (-not (Test-Path (Join-Path $temp $k))) { $fail += "缺文件：$k" }
    }
    if ($fail.Count -eq 0) { Write-Output "OK  关键文件 $($key.Count) 项全在位" }

    # 5) 体检
    python tools\audit\docs_audit.py --strict 2>&1 | Select-Object -Last 3 | ForEach-Object { Write-Output "    $_" }
    if ($LASTEXITCODE -ne 0) { $fail += "docs_audit 未通过" } else { Write-Output "OK  docs_audit --strict" }

    python tools\audit\gap_audit.py --strict 2>&1 | Select-Object -Last 2 | ForEach-Object { Write-Output "    $_" }
    if ($LASTEXITCODE -ne 0) { $fail += "gap_audit 未通过" } else { Write-Output "OK  gap_audit --strict" }

    python tools\audit\claim_audit.py --log 2>&1 | Select-Object -First 4 | ForEach-Object { Write-Output "    $_" }
    if ($LASTEXITCODE -ne 0) { $fail += "claim_audit 未通过" } else { Write-Output "OK  claim_audit --log" }

    python tools\gap\selftest.py 2>&1 | Select-Object -Last 2 | ForEach-Object { Write-Output "    $_" }
    if ($LASTEXITCODE -ne 0) { $fail += "通用版 selftest 未通过" } else { Write-Output "OK  tools\gap\selftest.py" }

    # 6) 钩子可重装（在克隆里装一次，验证正文随包同行）
    powershell -ExecutionPolicy Bypass -File tools\audit\install_hooks.ps1 2>&1 | ForEach-Object { Write-Output "    $_" }
    if (-not (Test-Path (Join-Path $temp '.git\hooks\pre-commit'))) { $fail += "钩子无法从包内重装" } else { Write-Output "OK  钩子可从包内重装" }
} finally {
    Pop-Location
}

if ($KeepTemp) {
    Write-Output "临时目录保留：$temp"
} else {
    Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path $temp) { Write-Output "WARN 临时目录未清干净（文件占用）：$temp" }
}

Write-Output ""
if ($fail.Count -eq 0) {
    Write-Output "PASS: 这份包可恢复，且恢复后的仓库体检全绿。"
    exit 0
} else {
    Write-Output "FAIL:"
    $fail | ForEach-Object { Write-Output "  - $_" }
    exit 1
}
