@echo off
setlocal
set "URL=http://127.0.0.1:8400/console"
set "ROOT=C:\Users\35342\Doubao\chats\2026-11-29\new-chat-1\daometa"

curl.exe -sS -m 2 -o NUL "%URL%" >nul 2>&1
if errorlevel 1 (
  echo Starting hub services...
  powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\tools\resilience\watchdog.py" --once >nul 2>&1
  timeout /t 4 /nobreak >nul
)

start "" "%URL%"
exit /b 0
