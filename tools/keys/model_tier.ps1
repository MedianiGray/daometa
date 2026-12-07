# model_tier.ps1 - read (and optionally set) the Doubao shell model tier.
# Reads:  Default\Preferences -> saman.local_storage_for_web."frontend-request-cache"
#         -> _DesktopActionBarBriefListRequestCacheDataV1.data.modeSelectData.menuConfV2
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\keys\model_tier.ps1
#   powershell -ExecutionPolicy Bypass -File tools\keys\model_tier.ps1 -Set person-mimo-v2-6-flash -Force
# NOTE: keep this file pure ASCII (PS 5.1 + BOM-less UTF-8 = ANSI 936 breakage).

param(
    [string]$Set = "",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$prefPath = Join-Path $env:LOCALAPPDATA "Doubao\User Data\Default\Preferences"

function Line($t) { Write-Host $t }

if (-not (Test-Path $prefPath)) { Line ("Preferences not found: " + $prefPath); exit 2 }

$bytes = [IO.File]::ReadAllBytes($prefPath)
$sha = [Security.Cryptography.SHA256]::Create().ComputeHash($bytes)
$hash12 = (($sha | ForEach-Object { $_.ToString("X2") }) -join "").Substring(0, 12)
Line ("== Preferences ==")
Line ("  size=" + $bytes.Length + " sha256_12=" + $hash12)

$raw = [Text.Encoding]::UTF8.GetString($bytes)
$j = $raw | ConvertFrom-Json
$cache = $j.saman.local_storage_for_web.'frontend-request-cache' | ConvertFrom-Json
$data = $cache._DesktopActionBarBriefListRequestCacheDataV1.data
$conf = $data.modeSelectData.menuConfV2

$map = $conf.default_select_mode_map
$master = $conf.model_list.item_list

function ModelName($itemId, $key) {
    foreach ($m in $master) {
        if (([string]$m.item_id -eq [string]$itemId) -and ([string]$m.model_item_key -eq [string]$key)) { return [string]$m.name }
    }
    return "?"
}

Line ""
Line "== current tier (default_select_mode_map) =="
foreach ($p in $map.PSObject.Properties) {
    $v = $p.Value
    Line ("  " + $p.Name.PadRight(9) + " mode_id=" + $v.mode_id + " item_id=" + $v.model.item_id + " key=" + $v.model.model_item_key + " name=" + (ModelName $v.model.item_id $v.model.model_item_key) + " effort=" + $v.reasoning_effort)
}

Line ""
Line "== selectable per mode =="
foreach ($it in $conf.mode_list.item_list) {
    $names = @()
    foreach ($m in $it.model_list.item_list) { $names += ([string]$m.name + "[" + $m.model_item_key + "]") }
    Line ("  " + [string]$it.name + " (mode_id=" + $it.mode_id + "): " + ($names -join ", "))
}

Line ""
Line "== model_info list (person-* tiers) =="
$person = @()
foreach ($m in $master) {
    if ([string]$m.model_item_key -like "person-*") { $person += [string]$m.name + " -> " + $m.model_item_key }
}
Line ("  " + $person.Count + " entries")
foreach ($x in $person) { Line ("    " + $x) }

if ($Set -ne "") {
    Line ""
    if (-not $Force) { Line ("dry-run: would set office/creation to " + $Set + " (pass -Force to write)"); exit 0 }
    $proc = Get-Process -Name "Doubao" -ErrorAction SilentlyContinue
    if ($proc) { Line ("REFUSED=shell_running (" + $proc.Count + " processes); close Doubao first"); exit 3 }
    $match = $master | Where-Object { [string]$_.model_item_key -eq $Set } | Select-Object -First 1
    if ($null -eq $match) { Line ("REFUSED=unknown_tier " + $Set); exit 4 }
    $newModel = [pscustomobject]@{ item_id = [string]$match.item_id; model_item_key = [string]$match.model_item_key }
    foreach ($k in "office", "creation") {
        $map.$k.model = $newModel
    }
    # write back both places: the cache string inside Preferences
    $data.modeSelectData.menuConfV2.default_select_mode_map = $map
    $cache._DesktopActionBarBriefListRequestCacheDataV1.data = $data
    $j.saman.local_storage_for_web.'frontend-request-cache' = ($cache | ConvertTo-Json -Depth 100 -Compress)
    $backup = $prefPath + ".bak_" + (Get-Date -Format "yyyyMMdd_HHmmss")
    Copy-Item $prefPath $backup -Force
    Line ("backup=" + $backup)
    $out = $j | ConvertTo-Json -Depth 100 -Compress
    [IO.File]::WriteAllText($prefPath, $out, (New-Object Text.UTF8Encoding($false)))
    Line ("written size=" + $out.Length + " tier=" + $Set)
}

Line ""
Line "done"
