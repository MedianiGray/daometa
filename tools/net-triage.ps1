# =====================================================================
# 链路排障判定单（L-04 装置）：一条命令给出「卡在网卡/网线/频段/套餐」哪一层
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -File net-triage.ps1
# 只读，不改任何设置。中文输出，直接贴给别人看。
# =====================================================================

$ErrorActionPreference = 'Continue'
$line = ('=' * 62)

$line
'一、网卡与协商速率'
$line
$adapters = Get-NetAdapter | Where-Object { $_.Status -ne 'Disabled' } |
  Select-Object Name, InterfaceDescription, LinkSpeed, Status
$adapters | Format-Table -AutoSize | Out-String | Write-Output

$wired = $adapters | Where-Object { $_.InterfaceDescription -match 'Ethernet|GbE|Realtek|Intel\(R\) Ethernet' -and $_.InterfaceDescription -notmatch 'Virtual|VMware|VirtualBox|Wireless|WLAN' }
$wifi  = $adapters | Where-Object { $_.InterfaceDescription -match 'Wireless|WLAN|Wi-Fi|802\.11' }

$line
'二、默认路由（谁在走流量）'
$line
Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
  Select-Object InterfaceAlias, ifIndex, RouteMetric, NextHop |
  Sort-Object RouteMetric | Format-Table -AutoSize | Out-String | Write-Output

$line
'三、无线频段与协商速率'
$line
$wifiTxt = (netsh wlan show interfaces) -join "`n"
if ($wifiTxt -match 'State\s+:\s+connected') {
  $ssid    = if ($wifiTxt -match 'SSID\s+:\s+(.+)') { $Matches[1].Trim() } else { '?' }
  $radio   = if ($wifiTxt -match 'Radio type\s+:\s+(.+)') { $Matches[1].Trim() } else { '?' }
  $channel = if ($wifiTxt -match 'Channel\s+:\s+(\d+)') { [int]$Matches[1] } else { 0 }
  $rx      = if ($wifiTxt -match 'Receive rate \(Mbps\)\s+:\s+([\d\.]+)') { [double]$Matches[1] } else { 0 }
  $tx      = if ($wifiTxt -match 'Transmit rate \(Mbps\)\s+:\s+([\d\.]+)') { [double]$Matches[1] } else { 0 }
  $signal  = if ($wifiTxt -match 'Signal\s+:\s+(.+)') { $Matches[1].Trim() } else { '?' }
  "SSID=$ssid  协议=$radio  信道=$channel  收=$rx Mbps  发=$tx Mbps  信号=$signal"
  $band = if ($channel -ge 32) { '5GHz' } elseif ($channel -ge 1) { '2.4GHz' } else { '未知' }
  "频段判定=$band"
} else {
  '无线未连接'
  $band = 'none'
}

$line
'四、无线网卡「首选频带」设置'
$line
try {
  $p = Get-NetAdapterAdvancedProperty -Name ($wifi | Select-Object -First 1).Name -RegistryKeyword 'RoamingPreferredBandType' -ErrorAction Stop
  "当前=$($p.DisplayValue)（注册值 $($p.RegistryValue)）  可选：0 无首选项 / 1 首选 2.4G / 2 首选 5G"
} catch { '无线网卡无此属性（或未安装驱动）' }

$line
'五、判定'
$line
$verdict = @()

# 有线判定
if ($wired) {
  foreach ($w in $wired) {
    if ($w.Status -ne 'Up') {
      $verdict += "[有线] $($w.Name)：$($w.Status)，未接。要走有线先插线。"
    } elseif ($w.LinkSpeed -match '^100\s*Mbps') {
      $verdict += "[有线] $($w.Name)：协商 100 Mbps。网卡若是千兆（GbE），**瓶颈在网线或对端口**，换 Cat5e 以上并插千兆口可回到 1000 Mbps。"
    } elseif ($w.LinkSpeed -match '^1\s*Gbps|^2\.5\s*Gbps') {
      $verdict += "[有线] $($w.Name)：$($w.LinkSpeed)，链路正常，跑不满就查套餐与对端。"
    } else {
      $verdict += "[有线] $($w.Name)：$($w.LinkSpeed)。"
    }
  }
}

# 无线判定
if ($band -eq '2.4GHz') {
  $verdict += "[无线] 现在在 2.4GHz（信道 $channel，协商 $rx Mbps）。若周边有 5G 信号，先把首选频带设 5G：Set-NetAdapterAdvancedProperty -Name WLAN -RegistryKeyword RoamingPreferredBandType -RegistryValue 2（会瞬断几秒）。"
} elseif ($band -eq '5GHz') {
  if ($rx -le 200) {
    $verdict += "[无线] 在 5GHz 但协商只有 $rx Mbps，检查信号强度与 AP 的 80MHz 是否开启。"
  } else {
    $verdict += "[无线] 在 5GHz，协商 $rx Mbps，物理上限附近，可接受。"
  }
}

# 满载延迟判定（需要有人做过 Ookla 满载测试，这里只给判据）
$verdict += '[延迟] 空闲延迟正常、满载延迟 >200 ms 即为缓冲膨胀（bufferbloat），成因在 AP/路由器排队，客户端改不了；做法是应用层限速到链路 80%。'

$verdict | ForEach-Object { " - $_" }

$line
'提示：本脚本只读不写；测吞吐另用 Ookla 官方 CLI，固定节点，连测两轮。'
$line
