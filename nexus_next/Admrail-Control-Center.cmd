@echo off
setlocal
title Admrail ERP - Control Center
set "SCRIPT=%~dp0Admrail-Control-Center.ps1"
if not exist "%SCRIPT%" (
  echo ERROR: Admrail-Control-Center.ps1 was not found.
  echo Expected: "%SCRIPT%"
  pause
  exit /b 1
)
rem Windows Forms must run on a single-threaded apartment (STA).
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -STA -ExecutionPolicy Bypass -File "%SCRIPT%"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo Admrail Control Center exited with code %RC%.
  pause
)
exit /b %RC%
