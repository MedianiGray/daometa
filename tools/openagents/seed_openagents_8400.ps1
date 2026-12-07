# seed_openagents_8400.ps1
# Point the OpenAgents Launcher's LOCAL agents at the daometa hub on 8400.
#
# KEEP PURE ASCII. Windows PowerShell 5.1: no ternary operator, no ??.
#
# Why an env file and not a config toggle:
#   The launcher stores every local agent's model credentials as
#   %USERPROFILE%\.openagents\env\<type>.env  (key=value, one per line).
#   At launch it loads that file, maps the generic LLM_* names onto the
#   provider names the agent reads, and hands the result to the agent process.
#   For the "deepseek" agent (which is DeepSeek Harness, run headless from a
#   private DSH_HOME) a base URL ending in a version segment such as /v1 is
#   classified as an OpenAI-compatible gateway, so the adapter writes its own
#   cordis.patch.yml with api: openai-completions and that baseURL.
#   Nothing inside the Electron shell has to be patched.
#
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File seed_openagents_8400.ps1
#   powershell ... -Model "pro/doubao-seed-2-1-pro-260915"
#   powershell ... -Agents deepseek,opencode -SkipProbe
#
# The model id MUST keep its hub route prefix (ark/ pro/ ds/ kimi/ glm/ local/),
# otherwise the hub falls through to its default route and answers with the
# local 1.5B model.

param(
    [string]$Hub = 'http://127.0.0.1:8400/v1',
    [string]$Model = 'ark/doubao-seed-2-1-turbo-260628',
    [string]$Key = 'hub-local-8400',
    [string[]]$Agents = @('deepseek', 'opencode', 'codex'),
    [switch]$SkipProbe
)

$ErrorActionPreference = 'Stop'
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$home2 = $env:USERPROFILE
if (-not $home2) { Write-Output '[fail] USERPROFILE is empty'; exit 1 }

$envDir = Join-Path (Join-Path $home2 '.openagents') 'env'
if (-not (Test-Path $envDir)) { New-Item -ItemType Directory -Path $envDir -Force | Out-Null }

Write-Output ('[info] env dir = ' + $envDir)
Write-Output ('[info] hub     = ' + $Hub)
Write-Output ('[info] model   = ' + $Model)

# --- 1. is the hub up? -------------------------------------------------------
if (-not $SkipProbe) {
    $probeUrl = $Hub.TrimEnd('/') + '/models'
    $ok = $false
    try {
        $r = Invoke-WebRequest -Uri $probeUrl -TimeoutSec 6 -UseBasicParsing
        if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 400) { $ok = $true }
        Write-Output ('[ok]   hub probe ' + $probeUrl + ' -> ' + $r.StatusCode)
    } catch {
        Write-Output ('[warn] hub probe failed: ' + $_.Exception.Message)
        Write-Output '       start it first:  powershell -File I:\AI\tokenhub\start-ai.ps1'
    }
    if (-not $ok) { Write-Output '[warn] continuing anyway - the env file is still valid' }
}

# --- 2. per agent variable sets ---------------------------------------------
function Get-AgentVars([string]$type) {
    $map = [ordered]@{}
    if ($type -eq 'deepseek') {
        $map['DEEPSEEK_API_KEY']  = $Key
        $map['DEEPSEEK_BASE_URL'] = $Hub
        $map['DEEPSEEK_MODEL']    = $Model
    } elseif ($type -eq 'opencode') {
        # LLM_* is the generic trio the launcher resolves; OPENAI_* is what the
        # OpenCode CLI actually reads, so both are written to leave no doubt.
        $map['LLM_API_KEY']    = $Key
        $map['LLM_BASE_URL']   = $Hub
        $map['LLM_MODEL']      = $Model
        $map['OPENAI_API_KEY'] = $Key
        $map['OPENAI_BASE_URL'] = $Hub
        $map['OPENCODE_MODEL'] = $Model
    } elseif ($type -eq 'codex') {
        $map['LLM_API_KEY']     = $Key
        $map['LLM_BASE_URL']    = $Hub
        $map['LLM_MODEL']       = $Model
        $map['OPENAI_API_KEY']  = $Key
        $map['OPENAI_BASE_URL'] = $Hub
        $map['CODEX_MODEL']     = $Model
    } elseif ($type -eq 'claude') {
        # Only useful if the hub ever speaks the Anthropic Messages API.
        # It does not today, so this is written but left unwired on purpose.
        $map['LLM_API_KEY']    = $Key
        $map['LLM_BASE_URL']   = $Hub
        $map['LLM_MODEL']      = $Model
    } else {
        $map['LLM_API_KEY']  = $Key
        $map['LLM_BASE_URL'] = $Hub
        $map['LLM_MODEL']    = $Model
    }
    return $map
}

# --- 3. merge, never clobber ------------------------------------------------
function Merge-EnvFile([string]$path, $vars) {
    $lines = @()
    $kept = 0
    if (Test-Path $path) {
        Copy-Item -LiteralPath $path -Destination ($path + '.bak-' + $stamp) -Force
        $existing = [IO.File]::ReadAllLines($path, [Text.Encoding]::UTF8)
        foreach ($line in $existing) {
            $t = $line.Trim()
            if ($t -eq '' -or $t.StartsWith('#')) { $lines += $line; continue }
            $i = $t.IndexOf('=')
            if ($i -lt 1) { $lines += $line; continue }
            $k = $t.Substring(0, $i).Trim()
            if ($vars.Contains($k)) { continue }   # drop, rewritten below
            $lines += $line
            $kept = $kept + 1
        }
    }
    foreach ($k in $vars.Keys) {
        $v = [string]$vars[$k]
        if ($v -ne '') { $lines += ($k + '=' + $v) }
    }
    $text = ($lines -join "`n") + "`n"
    $utf8 = New-Object Text.UTF8Encoding($false)
    [IO.File]::WriteAllText($path, $text, $utf8)
    return $kept
}

$written = @()
foreach ($a in $Agents) {
    $file = Join-Path $envDir ($a + '.env')
    $vars = Get-AgentVars $a
    $kept = Merge-EnvFile $file $vars
    $written += $file
    Write-Output ('[ok]   ' + $file + '  (vars=' + $vars.Count + ' kept=' + $kept + ')')
}

# --- 4. read back -----------------------------------------------------------
foreach ($f in $written) {
    Write-Output ('--- ' + (Split-Path $f -Leaf) + ' ---')
    Get-Content -LiteralPath $f -Encoding UTF8 | ForEach-Object { Write-Output ('    ' + $_) }
}

Write-Output '[done] next: open the OpenAgents launcher, add the agent, keep the model id as-is.'
Write-Output '       the agent will show as configured because the env file carries a key.'
Write-Output '       usage still lands in I:\AI\logs\usage.jsonl with client=deepseek-harness/*'
