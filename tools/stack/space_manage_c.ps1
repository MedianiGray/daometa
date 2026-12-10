$LOGPATH = 'I:\AI\logs\space_c.txt'
[System.IO.File]::AppendAllText($LOGPATH, ("=== start " + (Get-Date).ToString('HH:mm:ss') + "`r`n"), (New-Object System.Text.UTF8Encoding($false)))

$g = 'C:\AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf'
if (Test-Path -LiteralPath $g) {
    [System.IO.File]::AppendAllText($LOGPATH, ("DUP delete " + $g + " (I 侧同哈希留档)`r`n"), (New-Object System.Text.UTF8Encoding($false)))
    Remove-Item -LiteralPath $g -Force -ErrorAction SilentlyContinue
}
if ((Test-Path 'C:\AI\models') -and (@(Get-ChildItem 'C:\AI\models' -Force).Count -eq 0)) {
    Remove-Item 'C:\AI\models' -Force -ErrorAction SilentlyContinue
    [System.IO.File]::AppendAllText($LOGPATH, "DUP models 空目录已删`r`n", (New-Object System.Text.UTF8Encoding($false)))
}

$pairs = @(
  @{ s = 'C:\Users\35342\AppData\Roaming\kingsoft'; d = 'I:\UserData\35342\AppData\Roaming\kingsoft' },
  @{ s = 'C:\Users\35342\AppData\Roaming\Tencent';  d = 'I:\UserData\35342\AppData\Roaming\Tencent' }
)
foreach ($p in $pairs) {
    $s = $p.s; $d = $p.d
    if (-not (Test-Path -LiteralPath $s)) {
        [System.IO.File]::AppendAllText($LOGPATH, ("MOVE skip " + $s + "`r`n"), (New-Object System.Text.UTF8Encoding($false)))
        continue
    }
    $it = Get-Item -LiteralPath $s -Force
    if ($it.LinkType) {
        [System.IO.File]::AppendAllText($LOGPATH, ("MOVE skip " + $s + " already-link`r`n"), (New-Object System.Text.UTF8Encoding($false)))
        continue
    }
    $parent = Split-Path $d -Parent
    if (-not (Test-Path -LiteralPath $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
    $r = robocopy $s $d /E /MOVE /R:2 /W:2 /NFL /NDL /NJH /NJS /NP
    $code = $LASTEXITCODE
    if ($code -lt 8) {
        if (Test-Path -LiteralPath $s) { Remove-Item -LiteralPath $s -Recurse -Force -ErrorAction SilentlyContinue }
        New-Item -ItemType Junction -Path $s -Target $d -Force | Out-Null
        $chk = Get-Item -LiteralPath $s -Force
        [System.IO.File]::AppendAllText($LOGPATH, ("MOVE ok " + $s + " -> " + $d + " code=" + $code + " link=" + $chk.LinkType + "`r`n"), (New-Object System.Text.UTF8Encoding($false)))
    }
    else {
        [System.IO.File]::AppendAllText($LOGPATH, ("MOVE ERR " + $s + " code=" + $code + "`r`n"), (New-Object System.Text.UTF8Encoding($false)))
    }
}
[System.IO.File]::AppendAllText($LOGPATH, ("=== end " + (Get-Date).ToString('HH:mm:ss') + (' free C={0:N2} I={1:N2} GB' -f ((Get-PSDrive C).Free / 1GB), ((Get-PSDrive I).Free / 1GB)) + "`r`n"), (New-Object System.Text.UTF8Encoding($false)))
