@echo off
setlocal EnableExtensions
set "ROOT=%~dp0"

rem Compatibility entry point: keep the legacy filename, but use the single
rem supported setup flow so PostgreSQL roles, secrets, migrations and owner
rem bootstrap are configured consistently.
if not exist "%ROOT%Setup-Admrail.cmd" (
  echo The supported Setup-Admrail.cmd file is missing.
  pause
  exit /b 2
)
call "%ROOT%Setup-Admrail.cmd"
exit /b %ERRORLEVEL%
