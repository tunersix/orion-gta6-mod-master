@echo off
title Kerosene previews
rem Kerosene spawner pictures follow the car packs that are on (game must be closed).
py -3 "%~dp0kerosene_previews.py" refresh
echo.
pause
