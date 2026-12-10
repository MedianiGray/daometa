# space_i4.ps1 — 用 robocopy /L 清点模式测 I: 各级目录字节（快，不建对象）
$log = 'I:\AI\logs\space_i4.txt'
function W($m){ $m | Out-File $log -Append -Encoding utf8 }
function SizeOf($p){
    $out = & robocopy $p 'NULL' /L /S /NJH /NJS:0 /BYTES /XJ /R:0 /W:0 /NC /NDL /NFL /NP 2>$null
    $line = $out | Where-Object { $_ -match 'Bytes\s*:' } | Select-Object -First 1
    if($line){
        $nums = [regex]::Matches($line, '([0-9\.]+)')
        if($nums.Count -ge 1){ return [double]$nums[0].Value }
    }
    return 0
}
W ('=== start ' + (Get-Date).ToString('HH:mm:ss'))
W '--- I: 一级 ---'
$tops = Get-ChildItem 'I:\' -Directory -Force -ErrorAction SilentlyContinue | Where-Object { -not $_.LinkType }
$total = 0
foreach($t in $tops){
    $s = SizeOf $t.FullName
    $total += $s
    W ('  {0,-34} {1,8:N2} GB' -f $t.Name, ($s/1GB))
}
W ('  一级合计 {0:N2} GB ; free {1:N2} GB' -f ($total/1GB), ((Get-PSDrive I).Free/1GB))
W '--- I:\AI 二级 ---'
foreach($d in (Get-ChildItem 'I:\AI' -Directory -Force | Where-Object { -not $_.LinkType })){
    $s = SizeOf $d.FullName
    W ('  AI\{0,-28} {1,8:N2} GB' -f $d.Name, ($s/1GB))
}
W '--- I:\UserData 二级 ---'
foreach($d in (Get-ChildItem 'I:\UserData' -Directory -Force -ErrorAction SilentlyContinue | Where-Object { -not $_.LinkType })){
    $s = SizeOf $d.FullName
    W ('  UD\{0,-28} {1,8:N2} GB' -f $d.Name, ($s/1GB))
}
W ('=== end ' + (Get-Date).ToString('HH:mm:ss'))
