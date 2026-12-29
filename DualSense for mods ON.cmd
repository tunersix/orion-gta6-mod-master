@echo off
title DualSense for mods ON
rem VISE mods (web shooters, skate) see the DualSense: Vodka reads it through SDL. Turns off Vodka's own adaptive
rem triggers and light bar; USB haptics keep working. Close the game AND Americas Launcher first, then reopen it.
py -3 "%~dp0ds_sdl.py" on
setx LARP_DS_SDL 1 >nul && echo Saved LARP_DS_SDL=1 as a Windows user setting.
echo Now fully close Americas Launcher (also from the tray) and open it again before launching.
echo.
pause
