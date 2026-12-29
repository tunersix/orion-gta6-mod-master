@echo off
title Fix achievements
echo Undoes achievements that unlocked all at once (that happens on SixM servers).
echo Close the game first.
echo.
py -3 "%~dp0gta6tools.py" achievements fix
echo.
pause
