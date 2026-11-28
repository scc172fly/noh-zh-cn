@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" -Action Install %*
set "result=%errorlevel%"
pause
exit /b %result%
