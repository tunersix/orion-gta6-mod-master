@echo off
title DualSense for mods OFF
rem Back to Vodka's own DualSense reader (adaptive triggers, light bar). Close the game and Americas Launcher first.
py -3 "%~dp0ds_sdl.py" off
reg delete "HKCU\Environment" /v LARP_DS_SDL /f >nul 2>nul
echo Removed LARP_DS_SDL. Reopen Americas Launcher before launching.
echo.
pause
