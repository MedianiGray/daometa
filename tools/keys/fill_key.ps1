# fill_key.ps1 - put one cloud API key into the hub and prove it took effect.
#
# Why: keys.env held only comment lines, and the hub loads keys at startup, so simply
# editing the file while the hub runs does nothing. The hub exposes POST /api/routes
# which writes keys.env, sets os.environ and reloads config in one shot - no restart.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\keys\fill_key.ps1 -Provider ark -Key "xxxx"
#   ... -Provider or -Key "sk-or-v1-..." -NoLive      (skip the live call)
#   ... -Provider ark -DryRun                          (show target var, send nothing)
#
# Providers map to the routes defined in I:\AI\config\hub.json:
#   ark -> ARK_API_KEY          (ark.cn-beijing.volces.com, the 19-tier source)
#   ds  -> DEEPSEEK_API_KEY
#   kimi-> MOONSHOT_API_KEY
#   glm -> ZHIPU_API_KEY
#   or  -> OPENROUTER_API_KEY
#   siliconflow -> SILICONFLOW_API_KEY (no route uses it yet)
#   dashscope   -> DASHSCOPE_API_KEY   (no route uses it yet)
#
# NOTE: keep this file pure ASCII (PS 5.1 + BOM-less UTF-8 = ANSI 936 breakage).
# The key is never echoed; only its length is printed.

param(
    [string]$Provider = "",
    [string]$Key = "",
    [string]$Hub = "http://127.0.0.1:8400",
    [switch]$NoLive,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$map = @{
    ark         = @{ env = "ARK_API_KEY";         route = "ark";  url = "https://console.volcengine.com/ark/region:ark+cn-beijing/apiKey" }
    ds          = @{ env = "DEEPSEEK_API_KEY";    route = "ds";   url = "https://platform.deepseek.com/api_keys" }
    kimi        = @{ env = "MOONSHOT_API_KEY";    route = "kimi"; url = "https://platform.moonshot.cn/console/api-keys" }
    glm         = @{ env = "ZHIPU_API_KEY";       route = "glm";  url = "https://open.bigmodel.cn/usercenter/apikeys" }
    or          = @{ env = "OPENROUTER_API_KEY";  route = "or";   url = "https://openrouter.ai/keys" }
    siliconflow = @{ env = "SILICONFLOW_API_KEY"; route = "";     url = "https://cloud.siliconflow.cn/account/ak" }
    dashscope   = @{ env = "DASHSCOPE_API_KEY";   route = "";     url = "https://bailian.console.aliyun.com/" }
}

$p = $Provider.ToLower()
if (-not $map.ContainsKey($p)) {
    "PROVIDERS=" + (($map.Keys | Sort-Object) -join ",")
    "USAGE: -Provider <name> -Key <key> [-NoLive] [-DryRun]"
    exit 2
}

$t = $map[$p]
"provider=$p env=$($t.env) route=$($t.route)"
if ($t.url) { "where=$($t.url)" }

if ($DryRun) {
    "DRY_RUN target=I:\AI\config\keys.env key_env=$($t.env) (nothing sent)"
    exit 0
}

if ([string]::IsNullOrWhiteSpace($Key)) {
    "REFUSED=empty_key  (get one at $($t.url), then pass it with -Key)"
    exit 2
}

if ($Key.Length -lt 8) { "REFUSED=key_too_short len=$($Key.Length)"; exit 2 }

$body = @{ name = $p; key = $Key } | ConvertTo-Json -Depth 3
try {
    $res = Invoke-RestMethod "$Hub/api/routes" -Method Post -ContentType "application/json" -Body $body -TimeoutSec 20
} catch {
    "FAILED post /api/routes -> " + $_.Exception.Message
    exit 3
}
if (-not $res.ok) { "FAILED hub refused: " + ($res | ConvertTo-Json -Compress); exit 3 }
"WRITTEN key=$($t.env) len=$($Key.Length) config=$($res.config)"

""
"== verify =="
$r = Invoke-RestMethod "$Hub/api/routes" -TimeoutSec 8
foreach ($x in $r.routes) {
    $flag = if ($x.hasKey) { "key-ok" } else { "no-key" }
    "  " + $x.name.PadRight(6) + " " + $flag
}

if ((-not $NoLive) -and $t.route -ne "") {
    ""
    "== live call via $($t.route) =="
    $lb = @{ model = $t.route; messages = @(@{ role = "user"; content = "ping, answer with one word" }); max_tokens = 16 } | ConvertTo-Json -Depth 5
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        $resp = Invoke-RestMethod "$Hub/v1/chat/completions" -Method Post -ContentType "application/json" -Body $lb -TimeoutSec 120
        $sw.Stop()
        "STATUS=200 MS=" + $sw.ElapsedMilliseconds
        "TEXT=" + $resp.choices[0].message.content
        "FALLBACK=" + $resp.'x-hub-fallback'
    } catch {
        $sw.Stop()
        "LIVE_FAILED MS=" + $sw.ElapsedMilliseconds + " -> " + $_.Exception.Message
        "hint: 401 = key wrong, 404 = model name wrong, timeout = network"
        exit 4
    }
}

""
"done"
