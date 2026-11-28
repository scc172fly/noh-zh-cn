@echo off
setlocal
cd /d "%~dp0.."
if not exist "hon-zh-cn\resources0.jz" (
    echo Run hon-zh-cn\build.py before launching.
    pause
    exit /b 1
)
start "" "bin\juvio.exe" -mod "heroes of newerth;hon-zh-cn"
