@echo off
title All car mods OFF
rem Close the game first.
py -3 "%~dp0car_mods_switch.py" off
echo.
pause
