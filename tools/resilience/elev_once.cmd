@echo off
rem 一次把需要管理员权限的事做完（memsched 主体改 SYSTEM + SYSTEM 身份验一次 --purge）。
rem 用法（任选其一）：
rem   1) 右键本文件 -> 以管理员身份运行
rem   2) 双击本文件，它会自己弹 UAC
rem   3) 在管理员 PowerShell 里：powershell -NoProfile -ExecutionPolicy Bypass -File I:\AI\tokenhub\elev_system.ps1
rem 说明：DISM 已于 2026-12-07 结案（可回收程序包 0 / 推荐清理 否），本脚本不再跑 DISM。
setlocal
set LOG=C:\Users\35342\AppData\Local\Temp\elev_b.log
net session >nul 2>&1
if not %errorlevel%==0 (
  echo 需要管理员权限，正在请求提权...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "I:\AI\tokenhub\elev_system.ps1"
echo.
echo ==== 日志 ====
type "%LOG%"
echo.
pause
