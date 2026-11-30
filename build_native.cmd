@echo off
setlocal
if "%~2"=="" (
  echo Usage: build_native.cmd player.cpp output.exe
  exit /b 2
)
where cl.exe >nul 2>nul
if errorlevel 1 (
  if not defined BRAWL_VCVARS (
    echo Use a Visual Studio x64 developer shell or set BRAWL_VCVARS to vcvars64.bat.
    exit /b 2
  )
  call "%BRAWL_VCVARS%"
  if errorlevel 1 exit /b 1
)
cl.exe /nologo /std:c++17 /O2 /EHsc /MT /utf-8 /I"%~dp0sdk" /Fo"%~dpn2.obj" /Fe"%~2" "%~1"
exit /b %errorlevel%
