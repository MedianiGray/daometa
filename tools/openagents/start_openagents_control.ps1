# OpenAgents control-plane launcher (with --control-port=8470)
#
# Why this exists:
#   The desktop app only starts its local control API (GET /status /agents /catalog,
#   POST /agents/* /chat/send) when configuredControlPort() returns a value.
#   Resolution order: argv "--control-port=<n>" -> env OPENAGENTS_CONTROL_PORT -> null.
#   A plain double-click start therefore has NO 8470 listener.
#
#   Env var does NOT work for the portable build: NSFX self-extract launches the inner
#   process via ShellExecute and does not inherit the parent environment. Use the arg.
#
# Layer 2: startControlServer rewrites ~\.openagents\control.token on every start,
#   so a token read before launch gives 401/timeouts that look like "port not listening".
#
# Layer 3 (learned the hard way): restarting the UI without killing the node daemon
#   leaves an orphan `node.exe agent-connector.js`. Two daemons then race on the same
#   dsh profile (one run hung for 7 minutes and finally died with exit 0xFFFFFFFF),
#   and every probe can be answered twice. So -Restart kills the whole stack.
#
# Policy: if the control plane is already healthy, do NOT relaunch. A needless restart
#   costs 5 minutes and risks the orphan-daemon race above.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\openagents\start_openagents_control.ps1
#   powershell -ExecutionPolicy Bypass -File tools\openagents\start_openagents_control.ps1 -Restart

param(
    [int]$Port = 8470,
    [string]$Portable = 'I:\AI\openagents\OpenAgents-1.1.19-win-x64-portable.exe',
    [string]$UserData = 'C:\Users\35342\AppData\Roaming\OpenAgents',
    [int]$TimeoutSec = 600,
    [int]$MaxWaitSec = 1500,
    [switch]$Restart
)

$ErrorActionPreference = 'Stop'
$tokenFile = Join-Path $HOME '.openagents\control.token'

function Test-Control([int]$p) {
    if (-not (Test-Path -LiteralPath $tokenFile)) { return $false }
    try {
        $tok = [IO.File]::ReadAllText($tokenFile).Trim()
        $null = Invoke-RestMethod -Uri "http://127.0.0.1:$p/status" -Headers @{ Authorization = "Bearer $tok" } -TimeoutSec 8
        return $true
    } catch { return $false }
}

function Stop-Stack([int]$p) {
    Get-Process -Name OpenAgents, 'OpenAgents-1.1.19-win-x64-portable' -ErrorAction SilentlyContinue |
        ForEach-Object { try { $_.Kill() } catch { } }
    Get-CimInstance Win32_Process -Filter "Name='node.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*agent-connector.js*' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 5
    for ($i = 0; $i -lt 15; $i++) {
        $c = Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue
        if (-not $c) { break }
        Start-Sleep -Seconds 2
    }
}

if (-not $Restart -and (Test-Control $Port)) {
    $tok = [IO.File]::ReadAllText($tokenFile).Trim()
    Write-Host ("control plane already UP on " + $Port + " - not relaunching")
    $st = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/status" -Headers @{ Authorization = "Bearer $tok" } -TimeoutSec 8
    Write-Host ("coreReady={0} daemonPid={1}" -f $st.coreReady, $st.daemonPid)
    $ag = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/agents" -Headers @{ Authorization = "Bearer $tok" } -TimeoutSec 10
    foreach ($a in $ag.agents) {
        Write-Host ("  {0,-14} state={1,-8} model={2}" -f $a.name, $a.state, $a.model)
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $Portable)) {
    Write-Host "portable not found: $Portable"
    exit 2
}

Write-Host 'stopping existing stack (UI + node daemon)...'
Stop-Stack $Port

$argLine = "--control-port=$Port --user-data-dir=`"$UserData`""
$proc = Start-Process -FilePath $Portable -ArgumentList $argLine -PassThru
Write-Host "launched pid=$($proc.Id) arg=$argLine"

# First start does node check, OTA bundle and npm probe. Measured on this box:
# 187 s when the port came up clean, 10 min in the worst case (docs/164). So the
# deadline is not fixed: it extends while the launcher/inner process is still alive,
# and it fails early the moment the process exits -- an exited process will never
# bind, and waiting the full budget only hides the reason.
$startAt = Get-Date
$deadline = $startAt.AddSeconds($TimeoutSec)
$maxDeadline = $startAt.AddSeconds($MaxWaitSec)
$ready = $false
$sawInner = $false
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 6
    if (-not (Test-Path -LiteralPath $tokenFile)) { continue }
    try {
        $tok = [IO.File]::ReadAllText($tokenFile).Trim()
        $st = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/status" `
            -Headers @{ Authorization = "Bearer $tok" } -TimeoutSec 8
        Write-Host ("control plane UP  coreReady={0} daemonPid={1} uptime={2}s" -f `
            $st.coreReady, $st.daemonPid, $st.uptimeSeconds)
        $ready = $true
        break
    } catch { }

    $alive = -not $proc.HasExited
    $innerN = @(Get-Process -Name 'OpenAgents' -ErrorAction SilentlyContinue).Count
    if ($innerN -gt 0 -and -not $sawInner) {
        $sawInner = $true
        Write-Host ("inner UI process up after " + [int]((Get-Date) - $startAt).TotalSeconds + "s; extending wait")
        $deadline = [DateTime]([Math]::Min($maxDeadline.Ticks, ((Get-Date).AddSeconds($TimeoutSec)).Ticks))
    }
    if (-not $alive -and $innerN -eq 0) {
        Write-Host ("launcher exited before binding " + $Port + " after " + [int]((Get-Date) - $startAt).TotalSeconds + "s")
        Write-Host 'hint: an exited portable never binds; check that no other instance holds the user-data dir, then relaunch'
        exit 4
    }
    Write-Host ("waiting... " + [int]((Get-Date) - $startAt).TotalSeconds + "s alive=" + $alive + " inner=" + $innerN)
}

if (-not $ready) {
    Write-Host ("control plane did not come up on port " + $Port + " within " + [int]((Get-Date) - $startAt).TotalSeconds + "s")
    Write-Host ("still running: launcher=" + (-not $proc.HasExited) + " inner=" + @(Get-Process -Name 'OpenAgents' -ErrorAction SilentlyContinue).Count)
    exit 3
}

$tok = [IO.File]::ReadAllText($tokenFile).Trim()
Write-Host "token (re-read after start): $tok"
Write-Host "agents:"
$ag = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/agents" `
    -Headers @{ Authorization = "Bearer $tok" } -TimeoutSec 10
foreach ($a in $ag.agents) {
    Write-Host ("  {0,-14} type={1,-9} state={2,-8} model={3}" -f $a.name, $a.type, $a.state, $a.model)
}
