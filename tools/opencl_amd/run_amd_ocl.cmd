@echo off
REM Start llama-server on the AMD Radeon R7 M440 via the OpenCL backend.
REM Verified working on 2026-12-06 (Iceland / GCN 1.0, 6 CU, 2 GB).
REM   exclusive pp64 ~55 t/s, tg32 ~7.4 t/s, correct output with FA enabled.
REM
REM Single-instance guard (added 2026-12-06): a second llama-server would also load
REM ~1 GiB into the same 2 GB card before failing to bind, and the two then fight
REM for the 6 CUs -- measured 3x slowdown (48 -> 14 t/s prefill, 7.4 -> 2.7 t/s decode).
REM So bail out early if 8430 is already listening.
setlocal
set GGML_OPENCL_PLATFORM=AMD
set GGML_OPENCL_AMD_GCN=1
REM Optional FA tile override, e.g. 128:128:32:32:1:0 (already the default)
REM set GGML_OPENCL_FA_TUNE=128:128:32:32:1:0

set PORT=8430
set BIN=I:\AI\work\llama.cpp\build-opencl\bin
set MODEL=C:\AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf

netstat -ano | findstr /R /C:"127.0.0.1:%PORT% .*LISTENING" >nul 2>&1
if not errorlevel 1 (
  echo [run_amd_ocl] port %PORT% already listening, skip launch
  endlocal
  exit /b 0
)

"%BIN%\llama-server.exe" -m "%MODEL%" -ngl 99 -c 2048 -b 512 -ub 512 ^
  --host 127.0.0.1 --port %PORT% --no-warmup --jinja
endlocal
