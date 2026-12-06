# 生成并校验一份离线裸仓库包（git bundle）。
#
# 为什么要有：GitHub 是异地副本，但它依赖“账号能进、网络能通”。bundle 是一个单文件，
# 里面就是完整仓库历史，断网、没账号也能 clone 回来。几百 KB，一年一次就够。
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File tools\maintenance\make_bundle.ps1
#   powershell -ExecutionPolicy Bypass -File tools\maintenance\make_bundle.ps1 -OutDir D:\backup
#
# 产物：<OutDir>\daometa-<yyyyMMdd-HHmm>.bundle 与同名的 .txt 摘要。
# 校验：脚本会自己跑 git bundle verify，并读出包内 HEAD 与提交数写进摘要。

param(
    [string]$Repo = "",
    [string]$OutDir = "C:\Users\35342\Documents\daometa-backup"
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($Repo)) {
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
if (-not (Test-Path (Join-Path $repoPath ".git"))) {
    Write-Output "STOP: $repoPath 不是 git 仓库根"
    exit 1
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmm"
$name = (Split-Path -Leaf $repoPath)
$bundle = Join-Path $OutDir "$name-$stamp.bundle"

Push-Location $repoPath
# git 把进度与 "is okay" 都写 stderr，PowerShell 会当成 ErrorRecord；这里只认退出码。
$ErrorActionPreference = 'Continue'
try {
    $branch = (git rev-parse --abbrev-ref HEAD).Trim()
    $head = (git rev-parse HEAD).Trim()
    $origin = ""
    try { $origin = (git rev-parse "origin/$branch").Trim() } catch { $origin = "" }

    if ($origin -and ($origin -ne $head)) {
        Write-Output "WARN: 本地 $($head.Substring(0,7)) 与 origin/$branch $($origin.Substring(0,7)) 不一致，先 push 再打包含义才完整"
    }

    git bundle create "$bundle" --all 2>&1 | ForEach-Object { Write-Output $_ }
    if ($LASTEXITCODE -ne 0) {
        Write-Output "STOP: git bundle create 失败"
        exit 1
    }

    $verify = (git bundle verify "$bundle" 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0 -or $verify -notmatch "is okay") {
        Write-Output "STOP: git bundle verify 失败"
        Write-Output $verify
        exit 1
    }

    $count = (git rev-list --count HEAD).Trim()
    $files = (git ls-files | Measure-Object -Line).Lines
    $size = [math]::Round((Get-Item $bundle).Length / 1KB, 1)
    $sha = (Get-FileHash -Path $bundle -Algorithm SHA256).Hash
} finally {
    Pop-Location
}

$lines = @(
    "仓库：$repoPath",
    "分支：$branch",
    "HEAD：$head",
    "origin/$branch：$origin",
    "提交数：$count",
    "跟踪文件：$files",
    "包大小：$size KB",
    "SHA256：$sha",
    "生成时间：$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')",
    "校验：git bundle verify 通过",
    "",
    "恢复：git clone `"$bundle`" daometa-restored",
    "     然后 cd daometa-restored 与 git remote add origin <远端>",
    "     再跑 tools\audit\install_hooks.ps1 与 tools\gap\install_gate.ps1（钩子正文已在仓库内，重装即恢复）",
    "验收：powershell -ExecutionPolicy Bypass -File tools\maintenance\verify_bundle.ps1 -Bundle `"$bundle`"",
    "      该脚本会克隆到临时目录、按本文件核对提交数/文件数/HEAD、跑三套体检与自测，然后清场"
)
$txt = [IO.Path]::ChangeExtension($bundle, ".txt")
[IO.File]::WriteAllText($txt, ($lines -join "`r`n") + "`r`n", (New-Object Text.UTF8Encoding $true))

Write-Output ""
Write-Output "OK: $bundle"
Write-Output "OK: $txt"
Write-Output ("HEAD " + $head.Substring(0,7) + " / 提交 " + $count + " / 跟踪文件 " + $files + " / " + $size + " KB")
Write-Output "提醒：包放在与仓库不同的物理盘上才有意义；放同一个盘只是多一个文件，不是多一份备份。"
