@echo off
setlocal
if "%~2"=="" (
  echo Usage: build_native.cmd player.cpp output.exe [--formal]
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
set "BRAWL_COMPILER_VERBOSE="
if /I "%~3"=="--formal" (
  if not "%VCToolsVersion%"=="14.44.35207" (
    echo Formal builds require MSVC x64 tools 14.44.35207.
    exit /b 2
  )
  if /I not "%VSCMD_ARG_TGT_ARCH%"=="x64" (
    echo Formal builds require an x64 compiler target.
    exit /b 2
  )
  set "BRAWL_COMPILER_VERBOSE=/Bv"
)
cl.exe %BRAWL_COMPILER_VERBOSE% /nologo /std:c++17 /O2 /EHsc /MT /utf-8 /I"%~dp0sdk" /Fo"%~dpn2.obj" /Fe"%~2" "%~1"
exit /b %errorlevel%
