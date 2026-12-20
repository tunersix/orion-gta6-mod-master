@echo off
rem Starts Orion without a console window. First time: py -3 -m pip install -r requirements.txt
where pyw >nul 2>nul && (start "" pyw -3 "%~dp0app\Orion.pyw" & exit /b)
where pythonw >nul 2>nul && (start "" pythonw "%~dp0app\Orion.pyw" & exit /b)
echo Python 3 wasn't found. Install it from python.org (with the "py launcher" option), then run this again.
pause
