# focus_harness.ps1 - bring the DeepSeek Harness window to the front.
# KEEP PURE ASCII. PowerShell 5.1 has no ternary operator.
#
# Why this exists: the Electron shell creates its main window minimized
# (rect -25600,-25600 / IsIconic=True), so a plain launch looks like
# "nothing happened" even though the process and the UI are alive.
# This script waits for the window, restores it, and puts it in front.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File focus_harness.ps1 [-TimeoutSec 60]

param([int]$TimeoutSec = 60)

Add-Type -Namespace DshFocus -Name Win -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
[DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
[DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
'@

$SW_RESTORE = 9
$SW_SHOW = 5

$deadline = (Get-Date).AddSeconds($TimeoutSec)
$hwnd = [IntPtr]::Zero

while ((Get-Date) -lt $deadline) {
    $procs = Get-Process -Name 'DeepSeek Harness' -ErrorAction SilentlyContinue
    foreach ($p in $procs) {
        if ($p.MainWindowHandle -ne 0) {
            $hwnd = [IntPtr]$p.MainWindowHandle
            break
        }
    }
    if ($hwnd -ne [IntPtr]::Zero) { break }
    Start-Sleep -Milliseconds 700
}

if ($hwnd -eq [IntPtr]::Zero) {
    Write-Output 'focus=fail (no window handle within timeout)'
    exit 1
}

if ([DshFocus.Win]::IsIconic($hwnd)) {
    [void][DshFocus.Win]::ShowWindow($hwnd, $SW_RESTORE)
} else {
    [void][DshFocus.Win]::ShowWindow($hwnd, $SW_SHOW)
}
Start-Sleep -Milliseconds 500

# Put it on the primary screen at a sane size, then raise it.
[void][DshFocus.Win]::SetWindowPos($hwnd, [IntPtr]::Zero, 120, 60, 1160, 760, 0x0040)
[void][DshFocus.Win]::BringWindowToTop($hwnd)
[void][DshFocus.Win]::SetForegroundWindow($hwnd)
Start-Sleep -Milliseconds 400

$ok = ([DshFocus.Win]::IsWindowVisible($hwnd) -and -not [DshFocus.Win]::IsIconic($hwnd))
if ($ok) {
    Write-Output ("focus=ok hwnd=" + $hwnd.ToInt64())
    exit 0
}
Write-Output ("focus=fail hwnd=" + $hwnd.ToInt64())
exit 1
