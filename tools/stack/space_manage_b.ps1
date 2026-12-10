$LOGPATH = 'I:\AI\logs\space_b.txt'
function W([string]$m){ [System.IO.File]::AppendAllText($LOGPATH, ($m + "`r`n"), (New-Object System.Text.UTF8Encoding($false))) }
W ('=== start ' + (Get-Date).ToString('HH:mm:ss'))
W ('free C={0:N2} I={1:N2} GB' -f ((Get-PSDrive C).Free/1GB), ((Get-PSDrive I).Free/1GB))

# 1) 清空回收站（C、I）
foreach($dl in 'C','I'){
    try { Clear-RecycleBin -DriveLetter $dl -Force -ErrorAction Stop; W ('RECYCLE ok  ' + $dl) }
    catch { W ('RECYCLE ERR ' + $dl + ' : ' + $_.Exception.Message) }
}
W ('after recycle: free C={0:N2} I={1:N2} GB' -f ((Get-PSDrive C).Free/1GB), ((Get-PSDrive I).Free/1GB))

# 2) 明确垃圾：旧系统/更新暂存/安装临时（I 盘为旧系统残留盘，当前 OS 在 C）
$junk = @(
 'I:\Config.Msi',
 'I:\msdownld.tmp',
 'I:\DeliveryOptimization',
 'I:\WUDownloadCache',
 'I:\SoftwareDistribution',
 'I:\WindowsCache',
 'I:\360RecycleBin',
 'I:\Windows',
 'I:\WpSystem',
 'I:\VirtualStore'
)
foreach($p in $junk){
    try{
        if(Test-Path -LiteralPath $p){
            Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction Stop
            W ('JUNK ok  ' + $p)
        } else { W ('JUNK skip ' + $p) }
    } catch { W ('JUNK ERR ' + $p + ' : ' + $_.Exception.Message) }
}
W ('after junk: free C={0:N2} I={1:N2} GB' -f ((Get-PSDrive C).Free/1GB), ((Get-PSDrive I).Free/1GB))

# 3) C 盘临时目录再清一遍（用户 temp）
$ut = $env:TEMP
try{
    Get-ChildItem $ut -Force -ErrorAction SilentlyContinue | ForEach-Object {
        try { Remove-Item $_.FullName -Recurse -Force -ErrorAction Stop } catch { }
    }
    W ('TEMP ok  ' + $ut)
} catch { W ('TEMP ERR ' + $_.Exception.Message) }

W ('=== end ' + (Get-Date).ToString('HH:mm:ss') + (' free C={0:N2} I={1:N2} GB' -f ((Get-PSDrive C).Free/1GB), ((Get-PSDrive I).Free/1GB)))
