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

rem Low watermark 600 MB. It used to be 1600, but with the 1.5B model resident
rem (~1.7 GB working set) free memory normally sits near 1.1 GB, so the old
rem threshold fired every 5 minutes, trimmed 15-22 Doubao processes, and made
rem Doubao re-read everything from disk (disk %time 197-603, queue 3-12).
"%PY%" "I:\AI\tokenhub\memsched.py" --auto --low 600 >> "%LOG%" 2>&1
