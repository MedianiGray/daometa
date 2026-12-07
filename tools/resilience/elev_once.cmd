@echo off
rem 一次把需要管理员权限的两件事做完：
rem   1) daometa-memsched 改成 SYSTEM 主体（解锁 --purge）
rem   2) DISM 组件存储分析与清理（清 WinSxS 里被取代的组件，C: 腾空间）
rem 用法：右键「以管理员身份运行」，或在管理员 PowerShell 里执行本文件。
setlocal
set LOG=C:\Users\35342\AppData\Local\Temp\elev_a.log
net session >nul 2>&1
if not %errorlevel%==0 (
  echo 需要管理员权限，正在请求提权...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\35342\AppData\Local\Temp\elev_a.ps1"
echo.
echo 完成，日志：%LOG%
type "%LOG%"
pause
