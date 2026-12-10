$LOGPATH = 'I:\AI\logs\space_i7.txt'
function W([string]$m){ [System.IO.File]::AppendAllText($LOGPATH, ($m + "`r`n"), (New-Object System.Text.UTF8Encoding($false))) }
W ('=== start ' + (Get-Date).ToString('HH:mm:ss'))
# 单次遍历每个根，按一级子目录汇总（跳过 reparse point）
$roots = @('I:\Users','I:\AI','I:\UserData','I:\Program Files','I:\Program Files (x86)','I:\ProgramData','I:\ProgramFiles','I:\ProgramFiles (x86)','I:\Cache','I:\Temp','I:\Downloads','I:\SystemBackup','I:\WindowsApps','I:\WindowsCache','I:\WUDownloadCache','I:\DeliveryOptimization','I:\MapData','I:\MailMasterData','I:\360Downloads','I:\电脑神器','I:\电脑神器下载','I:\待上传云盘','I:\下载','I:\移动云盘同步盘','I:\yidongyunpan','I:\DTLFolder','I:\SportsSoundsPro','I:\SoftwareDistribution','I:\BaiduNetdiskDownload','I:\VirtualStore','I:\msdownld.tmp','I:\Config.Msi','I:\WpSystem','I:\Windows')
foreach($root in $roots){
    if(-not (Test-Path -LiteralPath $root)){ continue }
    $sizes = @{}
    $files = Get-ChildItem -LiteralPath $root -Recurse -File -Force -ErrorAction SilentlyContinue -Attributes !ReparsePoint
    foreach($f in $files){
        $rel = $f.FullName.Substring($root.Length).TrimStart('\')
        $parts = $rel -split '\\'
        $k = if($parts.Count -gt 1){ $parts[0] } else { '(root files)' }
        $sizes[$k] = [double]$sizes[$k] + $f.Length
    }
    $tot = 0
    foreach($k in $sizes.Keys){ $tot += $sizes[$k] }
    W ('--- ' + $root + '  total=' + ('{0:N2}' -f ($tot/1GB)) + ' GB')
    $sizes.GetEnumerator() | Sort-Object -Property Value -Descending | Select-Object -First 12 | ForEach-Object {
        W ('      {0,-30} {1,8:N2} GB' -f $_.Key, ($_.Value/1GB))
    }
    W ('    files=' + $files.Count + '  at ' + (Get-Date).ToString('HH:mm:ss'))
}
W ('=== end ' + (Get-Date).ToString('HH:mm:ss') + ' free=' + ('{0:N2}' -f ((Get-PSDrive I).Free/1GB)))
