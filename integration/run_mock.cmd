@echo off
setlocal
if "%~1"=="" exit /b 2
where cl.exe >nul 2>nul
if errorlevel 1 (
  if not defined BRAWL_VCVARS exit /b 2
  call "%BRAWL_VCVARS%"
  if errorlevel 1 exit /b 1
)
python -B "%~dp0..\rehearse_event.py" "%~f1"
exit /b %errorlevel%
