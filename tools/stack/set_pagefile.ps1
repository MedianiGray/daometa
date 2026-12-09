# set_pagefile.ps1 - run elevated: J and I pagefiles to fixed sizes
$log = 'I:\AI\logs\pagefile_elev.txt'
function W($s) { Add-Content -Path $log -Value $s -Encoding UTF8 }
W ('start ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
W ('admin=' + ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator))

function TrySet([string]$drive, [int]$mb) {
  try {
    $pf = Get-CimInstance Win32_PageFileSetting | Where-Object { $_.Name -like ($drive + ':*') }
    if (-not $pf) { W ($drive + ': no pagefile entry'); return $false }
    $pf.InitialSize = $mb
    $pf.MaximumSize = $mb
    Set-CimInstance -InputObject $pf -ErrorAction Stop
    W ($drive + ' set ' + $mb + ' ok')
    return $true
  } catch {
    W ($drive + ' set ' + $mb + ' FAIL: ' + $_.Exception.Message)
    return $false
  }
}

# I: 10 GB as asked
TrySet 'I' 10240 | Out-Null

# J: 10 GB asked, but the volume is only 10 GB total; walk down until accepted
foreach ($mb in 10240, 9728, 9216, 8704, 8192) {
  if (TrySet 'J' $mb) { break }
}

W '--- current ---'
foreach ($pf in Get-CimInstance Win32_PageFileSetting) { W ($pf.Name + ' ' + $pf.InitialSize + ' ' + $pf.MaximumSize) }
W ('registry: ' + ((Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management').PagingFiles -join ' | '))
W 'done'
