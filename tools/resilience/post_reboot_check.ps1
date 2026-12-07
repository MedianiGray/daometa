# One command to run AFTER a reboot: wait for ports, check health, run one local task.
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\resilience\post_reboot_check.ps1
#   ... -SkipTask        (health only)
# NOTE: keep this file pure ASCII (PS 5.1 + BOM-less UTF-8 = ANSI 936 breakage).

param(
    [string]$Hub = "http://127.0.0.1:8400",
    [int]$WaitSeconds = 180,
    [switch]$SkipTask
)

$ErrorActionPreference = "Continue"

function Line($t) { Write-Host $t }

function Port-Open([string]$h, [int]$p) {
    try {
        $c = New-Object Net.Sockets.TcpClient
        $ok = $c.ConnectAsync($h, $p).Wait(1500)
        $c.Close()
        return $ok
    } catch { return $false }
}

Line "== ports =="
foreach ($p in 11434, 8420, 8400, 8430) {
    Line ("  " + $p + " open=" + (Port-Open "127.0.0.1" $p))
}

Line ""
Line "== wait for hub =="
$deadline = (Get-Date).AddSeconds($WaitSeconds)
$up = $false
while ((Get-Date) -lt $deadline) {
    if (Port-Open "127.0.0.1" 8400) { $up = $true; break }
    Start-Sleep -Seconds 3
}
if (-not $up) {
    Line ("hub not up after " + $WaitSeconds + "s -> try: hub.ps1 up")
    exit 2
}

Line ""
Line "== health =="
try {
    $h = Invoke-RestMethod "$Hub/healthz" -TimeoutSec 8
    Line ("healthz ok=" + $h.ok + " infer=" + $h.infer + " queue=" + $h.queue)
} catch { Line ("healthz FAILED -> " + $_.Exception.Message) }

try {
    $r = Invoke-RestMethod "$Hub/api/routes" -TimeoutSec 8
    foreach ($x in $r.routes) { Line ("  route " + $x.name.PadRight(6) + " hasKey=" + $x.hasKey) }
    Line ("current=" + $r.current)
} catch { Line ("api/routes FAILED -> " + $_.Exception.Message) }

try {
    $m = Invoke-RestMethod "$Hub/api/mem" -TimeoutSec 8
    Line ("mem free/total=" + $m.free_mb + "/" + $m.total_mb + " level=" + $m.level)
} catch { Line "mem FAILED" }

if (-not $SkipTask) {
    Line ""
    Line "== one local task =="
    $body = @{ prompt = "reply with the single word: ok"; model = "local" } | ConvertTo-Json -Depth 5
    try {
        $t = Invoke-RestMethod "$Hub/api/task" -Method Post -ContentType "application/json" -Body $body -TimeoutSec 20
        Line ("task=" + $t.id + " status=" + $t.status)
        $id = $t.id
        $deadline = (Get-Date).AddSeconds(240)
        while ((Get-Date) -lt $deadline) {
            Start-Sleep -Seconds 4
            $d = Invoke-RestMethod "$Hub/api/task/$id" -TimeoutSec 15
            if ($d.task.status -ne "running") { break }
        }
        Line ("final status=" + $d.task.status + " elapsed=" + $d.task.elapsed_s + " chars=" + $d.task.chars)
        Line ("text=" + $d.task.text)
    } catch { Line ("task FAILED -> " + $_.Exception.Message) }
}

Line ""
Line "done"
