$LOGPATH = 'I:\AI\logs\space_i5.txt'
function W([string]$m){ [System.IO.File]::AppendAllText($LOGPATH, ($m + "`r`n"), (New-Object System.Text.UTF8Encoding($false))) }
function SizeOf([string]$p){
    $out = & robocopy $p 'NULL' /L /S /BYTES /XJ /R:0 /W:0 /NFL /NDL 2>$null
    $line = @($out | Where-Object { $_ -match '^\s*Bytes\s*:' })[0]
    if($line){
        $nums = [regex]::Matches($line, '[0-9]{2,}')
        if($nums.Count -ge 1){ return [double]$nums[0].Value }
    }
    return 0
}
W ('=== start ' + (Get-Date).ToString('HH:mm:ss'))
W '--- I: top ---'
$tops = Get-ChildItem 'I:\' -Directory -Force -ErrorAction SilentlyContinue | Where-Object { -not $_.LinkType }
$total = 0
foreach($t in $tops){
    $s = SizeOf $t.FullName
    $total += $s
    W ('  {0,-32} {1,9:N2} GB' -f $t.Name, ($s/1GB))
}
W ('  top-sum {0:N2} GB ; free {1:N2} GB' -f ($total/1GB), ((Get-PSDrive I).Free/1GB))
W '--- I:\AI sub ---'
foreach($d in (Get-ChildItem 'I:\AI' -Directory -Force | Where-Object { -not $_.LinkType })){
    W ('  AI\{0,-28} {1,9:N2} GB' -f $d.Name, ((SizeOf $d.FullName)/1GB))
}
foreach($base in 'I:\UserData\35342','I:\Program Files (x86)','I:\ProgramFiles','I:\ProgramFiles (x86)','I:\Cache','I:\Temp'){
    if(-not (Test-Path -LiteralPath $base)){ continue }
    W ('--- ' + $base + ' sub ---')
    foreach($d in (Get-ChildItem $base -Directory -Force -ErrorAction SilentlyContinue | Where-Object { -not $_.LinkType })){
        W ('  {0,-32} {1,9:N2} GB' -f $d.Name, ((SizeOf $d.FullName)/1GB))
    }
}
W ('=== end ' + (Get-Date).ToString('HH:mm:ss'))
