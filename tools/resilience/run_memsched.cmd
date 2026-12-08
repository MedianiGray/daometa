@echo off
rem Runs every 5 minutes as SYSTEM (task daometa-memsched).
rem The SYSTEM principal is what makes --purge possible: a user token lacks
rem SeProfileSingleProcessPrivilege, so NtSetSystemInformation cannot purge
rem the standby list from an interactive session.
rem
rem Manual probe: create I:\AI\config\.purge_probe and the next run below does
rem one --purge as SYSTEM and deletes the marker. Used to verify the capability
rem without a second UAC prompt.
set "PY=C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\python.exe"
set "LOG=I:\AI\logs\memsched.log"
set "PLOG=I:\AI\logs\purge.log"

if exist "I:\AI\config\.purge_probe" (
  echo [%DATE% %TIME%] probe purge as SYSTEM >> "%PLOG%"
  "%PY%" "I:\AI\tokenhub\memsched.py" --purge >> "%PLOG%" 2>&1
  del /q "I:\AI\config\.purge_probe"
)

rem Low watermark 300 MB: emergency only. At 600 MB it still fired whenever the
rem resident model plus Doubao sat near the free-memory line, trimmed their
rem working sets, and the apps re-read from disk. Free MB is not the number that
rem kills processes -- commit charge is (see docs/168).
"%PY%" "I:\AI\tokenhub\memsched.py" --auto --low 300 >> "%LOG%" 2>&1
