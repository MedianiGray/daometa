# One table that answers "how many of the 27 are actually there".
#
# Three different counts have been confused all along (docs/167, docs/169):
#   - created   : how many instances exist in daemon.yaml
#   - visible   : how many carry network/node_id, i.e. get grouped under the workspace
#                 in the client's 「本地智能体」 list (unbound instances are not counted)
#   - installed : how many have a CLI on disk (health.installed / catalog.installed)
#
# Exit code: 0 if all created instances are visible and every non-comingSoon type is
# installed; 5 if anything is missing (the table says which).
param(
  [string]$Control = 'http://127.0.0.1:8470'
)

$token = (Get-Content "$env:USERPROFILE\.openagents\control.token" -Raw).Trim()
$hdr = @{ Authorization = "Bearer $token" }

$cat = Invoke-RestMethod "$Control/catalog" -Headers $hdr -TimeoutSec 60
$agents = (Invoke-RestMethod "$Control/agents" -Headers $hdr -TimeoutSec 60).agents

$byType = @{}
foreach ($a in $agents) { $byType[$a.type] = $a }

$rows = @()
foreach ($x in $cat.catalog) {
  $a = $byType[$x.name]
  $created = [bool]$a
  $visible = $false
  if ($a) { $visible = [bool]$a.network }
  $installed = $false
  if ($a) { if ($a.health) { $installed = [bool]$a.health.installed } }
  $state = 'n/a'
  if ($a) { $state = $a.state }
  $rows += [pscustomobject]@{
    type      = $x.name
    created   = $(if ($created) { 'yes' } else { 'no' })
    visible   = $(if ($visible) { 'yes' } else { 'no' })
    installed = $(if ($installed) { 'yes' } else { 'no' })
    state     = $state
    soon      = $(if ($x.comingSoon) { 'comingSoon' } else { '' })
  }
}

$rows | Format-Table -AutoSize | Out-String -Width 120 | Write-Output

$nCreated = @($rows | Where-Object { $_.created -eq 'yes' }).Count
$nVisible = @($rows | Where-Object { $_.visible -eq 'yes' }).Count
$nInstalled = @($rows | Where-Object { $_.installed -eq 'yes' }).Count
$needInstalled = @($rows | Where-Object { $_.soon -ne 'comingSoon' }).Count
$missing = @($rows | Where-Object { $_.soon -ne 'comingSoon' -and $_.installed -ne 'yes' } | ForEach-Object { $_.type })

Write-Output ('created=' + $nCreated + '/' + @($cat.catalog).Count + '  visible=' + $nVisible + '  installed=' + $nInstalled + '/' + $needInstalled)

if ($nCreated -eq @($cat.catalog).Count -and $nVisible -eq $nCreated -and $missing.Count -eq 0) {
  Write-Output 'RESULT: PASS'
  exit 0
}
if ($missing.Count -gt 0) { Write-Output ('missing CLI: ' + ($missing -join ',')) }
Write-Output 'RESULT: FAIL'
exit 5
