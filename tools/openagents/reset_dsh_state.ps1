# reset_dsh_state.ps1 -- clear the corrupt half of a dsh private home and restart.
#
# Symptom this fixes (docs/162): the adapter logs "Running DeepSeek Harness:
# --profile headless --patch <private> dsh-task-N.md (NNNNN bytes ...)" and then
# nothing. No ledger row appears, and the child node.exe holds no sockets at all,
# so the run never reached the gateway -- it hangs inside local session restore.
# Cause: the persisted session store in the private DSH_HOME got corrupt. A
# fresh DSH_HOME answers the same tool-using prompt in under 30 s, so the fix is
# to move sessions/storages/tasks aside and let the adapter rebuild them.
#
# What is kept: profiles/, openagents.patch.yml, .anonymous-user-id. Those are
# configuration, not state, and rebuilding them is what costs 5 minutes.
#
# Exit 0 = ready after reset. 5 = control plane down. 4 = never became ready.

param(
    [string]$Name = 'deepseek-hub',
    [int]$ReadyBudgetSec = 180
)

$ErrorActionPreference = 'Stop'
$root = Join-Path $env:USERPROFILE '.openagents'
$tokenPath = Join-Path $root 'control.token'
$base = 'http://127.0.0.1:8470'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'

function Say($s) { Write-Output ('[' + (Get-Date -Format 'HH:mm:ss') + '] ' + $s) }

function Invoke-Ctl($method, $path, $body) {
    $h = @{ Authorization = 'Bearer ' + (([IO.File]::ReadAllText($tokenPath)).Trim()) }
    $req = @{ Uri = ($base + $path); Headers = $h; TimeoutSec = 25; UseBasicParsing = $true; Method = $method }
    if ($body) {
        $req.ContentType = 'application/json; charset=utf-8'
        $req.Body = [Text.Encoding]::UTF8.GetBytes($body)
    }
    $r = Invoke-WebRequest @req
    return ([Text.Encoding]::UTF8.GetString($r.RawContentStream.ToArray()))
}

if (-not (Test-Path $tokenPath)) { Say 'control.token missing'; exit 5 }
try { $null = Invoke-Ctl 'Get' '/status' $null } catch { Say ('control plane unreachable: ' + $_.Exception.Message); exit 5 }

# ---------- stop, then make sure no dsh child survives ----------
Say ('stopping ' + $Name)
try { $null = Invoke-Ctl 'Post' '/agents/stop' ('{"name":"' + $Name + '"}') } catch { Say ('stop failed: ' + $_.Exception.Message) }
Start-Sleep -Seconds 10
Get-CimInstance Win32_Process -Filter "Name='node.exe'" |
    Where-Object { $_.CommandLine -like '*@deepseek-ai\dsh*' } |
    ForEach-Object { Say ('killing leftover dsh pid ' + $_.ProcessId); Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 3

# ---------- find the private home for this agent ----------
$homes = Get-ChildItem (Join-Path $root 'dsh-homes') -Directory -Filter ('*_' + $Name + '-*') -ErrorAction SilentlyContinue
if (-not $homes) { Say ('no private home found for ' + $Name); exit 4 }
foreach ($h in $homes) {
    foreach ($sub in 'sessions', 'storages', 'tasks') {
        $p = Join-Path $h.FullName $sub
        if (-not (Test-Path -LiteralPath $p)) { continue }
        $dest = $p + '.bak-' + $stamp
        try {
            Move-Item -LiteralPath $p -Destination $dest -ErrorAction Stop
            Say ('moved ' + $sub + ' in ' + $h.Name)
        } catch {
            Say ('could not move ' + $sub + ': ' + $_.Exception.Message)
        }
    }
}

# ---------- start and wait for ready ----------
Say ('starting ' + $Name)
try { $null = Invoke-Ctl 'Post' '/agents/start' ('{"name":"' + $Name + '"}') } catch { Say ('start failed: ' + $_.Exception.Message); exit 4 }

$deadline = (Get-Date).AddSeconds($ReadyBudgetSec)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 10
    $o = (Invoke-Ctl 'Get' '/agents' $null) | ConvertFrom-Json
    $a = $o.agents | Where-Object { $_.name -eq $Name } | Select-Object -First 1
    Say ($Name + ': ' + $a.state + ' ready=' + $a.health.ready + ' reason=' + $a.health.reason)
    if ($a.state -eq 'running' -and $a.health.ready) {
        Say ($Name + ': ready after state reset (state backups use suffix .bak-' + $stamp + ')')
        exit 0
    }
}
Say ($Name + ': still not ready after ' + $ReadyBudgetSec + 's')
exit 4
