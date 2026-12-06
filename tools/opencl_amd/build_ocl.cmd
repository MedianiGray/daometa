@echo off
set VSDIR=C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools
call "%VSDIR%\VC\Auxiliary\Build\vcvars64.bat" >nul
set PATH=C:\Users\35342\AppData\Local\Programs\Python\Python312-cc\Scripts;%PATH%
cd /d I:\AI\work\llama.cpp
cmake -B build-opencl -G Ninja ^
 -DCMAKE_BUILD_TYPE=Release ^
 -DPython3_EXECUTABLE=C:/Users/35342/AppData/Local/Programs/Python/Python312-cc/python.exe ^
 -DGGML_OPENCL=ON ^
 -DGGML_OPENCL_TARGET_VERSION=200 ^
 -DGGML_OPENCL_EMBED_KERNELS=ON ^
 -DGGML_OPENCL_USE_ADRENO_KERNELS=OFF ^
 -DGGML_OPENCL_ADRENO_BIN_KERNELS_FETCH=OFF ^
 -DOpenCL_INCLUDE_DIR=I:/AI/work/opencl-sdk/include ^
 -DOpenCL_LIBRARY=I:/AI/work/opencl-sdk/lib/OpenCL.lib ^
 -DGGML_VULKAN=OFF -DGGML_CUDA=OFF -DGGML_HIP=OFF -DGGML_SYCL=OFF ^
 -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=ON ^
 -DLLAMA_BUILD_SERVER=ON ^
 -DCMAKE_RUNTIME_OUTPUT_DIRECTORY=I:/AI/downloads/oclbin
if errorlevel 1 exit /b 1
cmake --build build-opencl --config Release -j 8
if errorlevel 1 exit /b 1
echo BUILD_OK
