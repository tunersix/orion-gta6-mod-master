@echo off
title Watch a mod
echo Paste a mod's link (right-click pastes), then press Enter:
set /p LINK=
if "%LINK%"=="" goto :eof
py -3 "%~dp0gta6tools.py" watch "%LINK%"
echo.
pause
