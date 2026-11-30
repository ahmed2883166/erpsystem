@echo off
setlocal
set "ROOT=%~dp0"
set "TOOLKIT=%ROOT%Admrail-Owner-Toolkit\Start-Owner-Toolkit.cmd"
if not exist "%TOOLKIT%" (
  echo AdmRail Owner Toolkit is missing. Use the complete portable package.
  pause
  exit /b 2
)
call "%TOOLKIT%"
exit /b %ERRORLEVEL%
