$LOGPATH = 'I:\AI\logs\space_i6.txt'
function W([string]$m){ [System.IO.File]::AppendAllText($LOGPATH, ($m + "`r`n"), (New-Object System.Text.UTF8Encoding($false))) }
function SizeOf([string]$p){
    $out = & robocopy $p 'NULL' /L /S /BYTES /XJ /R:0 /W:0 /NFL /NDL 2>$null
    $line = @($out | Where-Object { $_ -match '^\s*Bytes\s*:' })[0]
    if($line){
        $nums = [regex]::Matches($line, '[0-9]{2,}')
        if($nums.Count -ge 1){ return [double]$nums[0].Value }
    }
    return -1
}
W ('=== start ' + (Get-Date).ToString('HH:mm:ss'))
$list = @(
 'I:\Windows',
 'I:\Users\35342\Desktop',
 'I:\Users\35342\Documents',
 'I:\Users\35342\Downloads',
 'I:\Users\35342\IDEProjects',
 'I:\Users\35342\PycharmProjects',
 'I:\Users\35342\PycharmMiscProject',
 'I:\Users\35342\source',
 'I:\Users\35342\VirtualBox VMs',
 'I:\Users\35342\Pictures',
 'I:\Users\35342\Videos',
 'I:\Users\35342\Music',
 'I:\Users\35342\OneDrive',
 'I:\Users\35342\AppData',
 'I:\AI',
 'I:\UserData\35342\Doubao',
 'I:\UserData\35342\DevCache',
 'I:\Program Files (x86)',
 'I:\Program Files',
 'I:\ProgramData',
 'I:\WindowsApps',
 'I:\Temp',
 'I:\Cache',
 'I:\Downloads',
 'I:\SystemBackup',
 'I:\System Volume Information'
)
foreach($p in $list){
    if(-not (Test-Path -LiteralPath $p)){ W ('  MISS ' + $p); continue }
    $s = SizeOf $p
    if($s -lt 0){ W ('  FAIL ' + $p) } else { W ('  {0,9:N2} GB  {1}' -f ($s/1GB), $p) }
}
W ('=== end ' + (Get-Date).ToString('HH:mm:ss') + ' free=' + ('{0:N2}' -f ((Get-PSDrive I).Free/1GB)))
