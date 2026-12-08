@echo off
rem C: is the tightest disk on this machine. Most of the reclaimable space sits
rem in WinSxS as superseded components, which only an elevated session can drop.
rem Run this once in a while; it needs one UAC click and does not touch user files.
setlocal
net session >nul 2>&1
if %errorlevel% neq 0 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
echo [1/2] component cleanup (superseded WinSxS)
Dism.exe /Online /Cleanup-Image /StartComponentCleanup /Quiet
echo [2/2] free space now
powershell -NoProfile -Command "Get-PSDrive C | ForEach-Object { 'C free = {0} GB' -f [math]::Round($_.Free/1GB,2) }"
echo done. log: I:\AI\logs\winsxs_clean.log
powershell -NoProfile -Command "Get-PSDrive C | ForEach-Object { '{0} {1} GB' -f (Get-Date -Format s), [math]::Round($_.Free/1GB,2) }" >> I:\AI\logs\winsxs_clean.log
pause
