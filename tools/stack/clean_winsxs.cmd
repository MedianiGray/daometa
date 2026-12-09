@echo off
rem C: is the tightest disk on this machine. WinSxS is the biggest single folder,
rem but DISM only removes components that are both superseded AND older than 30
rem days, so a recently updated box can legitimately reclaim nothing.
rem
rem   clean_winsxs.cmd            analyze + normal cleanup (safe)
rem   clean_winsxs.cmd reset      also /ResetBase: drop every superseded version,
rem                               no rollback of installed updates afterwards
setlocal
net session >nul 2>&1
if %errorlevel% neq 0 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
  exit /b
)
echo [0/3] analyze
Dism.exe /Online /Cleanup-Image /AnalyzeComponentStore
echo [1/3] component cleanup (superseded, older than 30 days)
Dism.exe /Online /Cleanup-Image /StartComponentCleanup /Quiet
if /i "%~1"=="reset" (
  echo [2/3] reset base - superseded versions are dropped permanently
  Dism.exe /Online /Cleanup-Image /StartComponentCleanup /ResetBase /Quiet
)
echo [3/3] free space now
powershell -NoProfile -Command "Get-PSDrive C | ForEach-Object { 'C free = {0} GB' -f [math]::Round($_.Free/1GB,2) }"
powershell -NoProfile -Command "Get-PSDrive C | ForEach-Object { '{0} {1} GB' -f (Get-Date -Format s), [math]::Round($_.Free/1GB,2) }" >> I:\AI\logs\winsxs_clean.log
timeout /t 20
