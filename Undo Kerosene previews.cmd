@echo off
title Kerosene previews
rem Kerosene shows the game's own spawner pictures again (puts game_folder= back in its settings.ini).
py -3 "%~dp0kerosene_previews.py" undo
echo.
pause
