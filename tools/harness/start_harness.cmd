@echo off
rem Start DeepSeek Harness against the daometa hub 8400 retrofit.
rem KEEP THIS FILE PURE ASCII + CRLF. cmd.exe parses batch files as OEM(936);
rem multi-byte comments desync the parser and break the script.
rem
rem Root fix baked in: the app dies at startup with
rem   ENOENT mkdir %USERPROFILE%\.dsh\profiles\desktop
rem when the harness home does not exist, so create it first.
setlocal

set "DSH_EXE=I:\Users\35342\AppData\Local\Programs\DeepSeek Harness\DeepSeek Harness.exe"
set "DSH_HOME_DIR=%USERPROFILE%\.dsh"

if not exist "%DSH_HOME_DIR%" mkdir "%DSH_HOME_DIR%"
if not exist "%DSH_HOME_DIR%\cordis.patch.yml" (
  echo [warn] no home patch: run tools\harness\install_patch.ps1
)

if not exist "%DSH_EXE%" (
  echo [fail] not found: %DSH_EXE%
  exit /b 1
)

netstat -ano | findstr /C:"127.0.0.1:8400" | findstr /C:"LISTENING" >nul
if errorlevel 1 echo [warn] hub 8400 not listening - run I:\AI\tokenhub\hub.ps1 up

start "" "%DSH_EXE%"

rem The shell creates its window minimized, so a bare launch looks dead.
rem Wait for the window and pull it to the front.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0focus_harness.ps1" -TimeoutSec 60

exit /b 0
