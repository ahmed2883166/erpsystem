@echo off
setlocal EnableExtensions
set "ROOT=%~dp0"

rem Legacy compatibility alias only. All setup now starts in the Owner Toolkit.
rem This file never runs database setup directly.
if not exist "%ROOT%Setup-Admrail.cmd" (
  echo The supported Setup-Admrail.cmd file is missing.
  pause
  exit /b 2
)
call "%ROOT%Setup-Admrail.cmd"
exit /b %ERRORLEVEL%
