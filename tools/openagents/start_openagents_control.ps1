# OpenAgents control-plane launcher (with --control-port=8470)
#
# Why this exists:
#   The desktop app only starts its local control API (GET /status /agents /catalog,
#   POST /agents/* /chat/send) when configuredControlPort() returns a value.
#   Resolution order: argv "--control-port=<n>" -> env OPENAGENTS_CONTROL_PORT -> null (no server).
#   A plain double-click start therefore has NO 8470 listener, which is layer 1 of the
#   "Unable to connect to the remote server" wall.
#
#   Env var does NOT work for the portable build: NSFX self-extract launches the inner
#   process via ShellExecute and does not inherit the parent environment. Use the arg.
#
# Layer 2: startControlServer rewrites ~\.openagents\control.token on every start.
#   Reusing the token read before launch gives 401/timeouts that look identical to
#   "port not listening". This script waits for the port, then re-reads the token.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\openagents\start_openagents_control.ps1
#   powershell -ExecutionPolicy Bypass -File tools\openagents\start_openagents_control.ps1 -Restart

param(
    [int]$Port = 8470,
    [string]$Portable = 'I:\AI\openagents\OpenAgents-1.1.19-win-x64-portable.exe',
    [string]$UserData = 'C:\Users\35342\AppData\Roaming\OpenAgents',
    [switch]$Restart
)

$ErrorActionPreference = 'Stop'
$tokenFile = Join-Path $HOME '.openagents\control.token'

if ($Restart) {
    Get-Process -Name OpenAgents, 'OpenAgents-1.1.19-win-x64-portable' -ErrorAction SilentlyContinue |
        ForEach-Object { $_.Kill() }
    Start-Sleep -Seconds 4
}

if (-not (Test-Path -LiteralPath $Portable)) {
    Write-Host "portable not found: $Portable"
    exit 2
}

$argLine = "--control-port=$Port --user-data-dir=`"$UserData`""
$proc = Start-Process -FilePath $Portable -ArgumentList $argLine -PassThru
Write-Host "launched pid=$($proc.Id) arg=$argLine"

# First start passes node check, OTA bundle and npm probe; 3-5 min on a slow network.
$deadline = (Get-Date).AddSeconds(300)
$ready = $false
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 5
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
}

if (-not $ready) {
    Write-Host "control plane did not come up on port $Port within 300s"
    exit 3
}

$tok = [IO.File]::ReadAllText($tokenFile).Trim()
Write-Host "token (re-read after start): $tok"
Write-Host "usage: Invoke-RestMethod -Uri http://127.0.0.1:$Port/agents -Headers @{Authorization='Bearer $tok'}"
Write-Host "agents:"
$ag = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/agents" `
    -Headers @{ Authorization = "Bearer $tok" } -TimeoutSec 10
foreach ($a in $ag.agents) {
    Write-Host ("  {0,-14} type={1,-9} state={2,-8} model={3}" -f $a.name, $a.type, $a.state, $a.model)
}
