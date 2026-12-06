@echo off
REM Start llama-server on the AMD Radeon R7 M440 via the OpenCL backend.
REM Verified working on 2026-12-06 (Iceland / GCN 1.0, 6 CU, 2 GB).
REM   pp64 ~55 t/s, tg32 ~7.7 t/s, correct output with FA enabled.
setlocal
set GGML_OPENCL_PLATFORM=AMD
set GGML_OPENCL_AMD_GCN=1
REM Optional FA tile override, e.g. 128:128:32:32:1:0 (already the default)
REM set GGML_OPENCL_FA_TUNE=128:128:32:32:1:0

set BIN=I:\AI\work\llama.cpp\build-opencl\bin
set MODEL=C:\AI\models\qwen2.5-1.5b-instruct-q4_k_m.gguf

"%BIN%\llama-server.exe" -m "%MODEL%" -ngl 99 -c 2048 -b 512 -ub 512 ^
  --host 127.0.0.1 --port 8430 --no-warmup --jinja
endlocal
