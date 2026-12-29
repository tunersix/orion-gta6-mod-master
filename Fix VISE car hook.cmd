@echo off
title Fix VISE car hook
echo Run this after updating VISE, so SixM can still register cars you spawn online.
py -3 "%~dp0gta6tools.py" vise-fix
echo.
pause
