# space_i3.ps1 — 只算 I: 一级/二级目录实体占用，跳过 reparse point（链接不重复计）
$log = 'I:\AI\logs\space_i3.txt'
function W($m){ $m | Out-File $log -Append -Encoding utf8 }
W ('=== start ' + (Get-Date).ToString('HH:mm:ss'))
$tops = Get-ChildItem 'I:\' -Directory -Force -ErrorAction SilentlyContinue
foreach($t in $tops){
    if($t.LinkType){ W ('LINK  {0,-30} -> {1}' -f $t.Name, $t.Target); continue }
    $sum = 0
    $inner = Get-ChildItem $t.FullName -Directory -Force -ErrorAction SilentlyContinue | Where-Object { -not $_.LinkType }
    foreach($d in $inner){
        $s = (Get-ChildItem $d.FullName -Recurse -File -Force -ErrorAction SilentlyContinue -Attributes !ReparsePoint | Measure-Object Length -Sum).Sum
        $sum += $s
        W ('  {0}\{1,-28} {2,7:N2} GB' -f $t.Name, $d.Name, ($s/1GB))
    }
    $root = (Get-ChildItem $t.FullName -File -Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
    $sum += $root
    W ('SUM {0,-30} {1,7:N2} GB' -f $t.Name, ($sum/1GB))
}
W ('=== end ' + (Get-Date).ToString('HH:mm:ss') + '  free=' + ('{0:N2}' -f ((Get-PSDrive I).Free/1GB)))
