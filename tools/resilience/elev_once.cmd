@echo off
rem One-shot elevated maintenance for the daometa hub.
rem KEEP THIS FILE PURE ASCII: cmd.exe parses batch in the OEM codepage (GBK here),
rem and UTF-8 Chinese bytes shift the parser, which used to eat characters
rem (powershell -> owershell) and abort the whole script.
rem Usage: 1) right click -> Run as administrator
rem        2) double click (it re-launches itself through UAC)
rem        3) admin cmd: powershell -NoProfile -ExecutionPolicy Bypass -File I:\AI\tokenhub\elev_system.ps1
rem DISM was closed on 2026-12-07 (0 reclaimable packages), so it is not run here.
setlocal
set "LOG=C:\Users\35342\AppData\Local\Temp\elev_b.log"
net session >nul 2>&1
if errorlevel 1 (
  echo [elev] administrator rights are required, asking UAC now ...
  echo [elev] click YES in the dialog, it auto-cancels after about 2 minutes.
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  if errorlevel 1 echo [elev] UAC was refused or timed out, nothing changed.
  exit /b
)
echo [elev] running as administrator, calling elev_system.ps1 ...
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "I:\AI\tokenhub\elev_system.ps1"
echo.
echo ==== %LOG% ====
if exist "%LOG%" (type "%LOG%") else (echo no log written)
echo.
pause
