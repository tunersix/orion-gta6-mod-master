@echo off
rem Builds the starter. Needs Microsoft's C++ compiler (Build Tools 2022), nothing else.
rem   build.cmd [folder]   where wevtapi.dll, plugins\ and mods\ go, ..\out without it
rem The same source and the same compiler give the same bytes, in any folder: /Brepro leaves out the time, and there is no debug data that names a folder.
setlocal
cd /d "%~dp0"
set OUT=%~f1
if "%~1"=="" set OUT=%~dp0..\out
set OBJ=%OUT%-obj
if not defined VCToolsInstallDir call "%ProgramFiles(x86)%\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
for %%d in ("%OBJ%" "%OUT%\mods" "%OUT%\plugins") do if not exist %%d mkdir %%d
ml64 /nologo /c /Fo"%OBJ%\forward.obj" forward.asm >nul || exit /b 1
rc /nologo /fo"%OBJ%\starter.res" starter.rc || exit /b 1
cl /nologo /c /std:c++17 /O2 /MT /W4 /EHsc /GS /Gy /Brepro /Zc:threadSafeInit- /Fo"%OBJ%\\" starter.cpp common.cpp image.cpp mods.cpp findgame.cpp paths.cpp guard.cpp storage.cpp zz-cnf-starter.cpp || exit /b 1
set LINKS=/nologo /dll /Brepro /opt:ref /opt:icf /incremental:no
pushd "%OBJ%"
link %LINKS% /out:"%OUT%\wevtapi.dll" /def:"%~dp0wevtapi.def" /implib:wevtapi.lib starter.obj common.obj image.obj mods.obj findgame.obj paths.obj guard.obj storage.obj forward.obj starter.res kernel32.lib user32.lib ole32.lib || exit /b 1
link %LINKS% /out:"%OUT%\plugins\zz-cnf-starter.asi" /implib:zz.lib zz-cnf-starter.obj kernel32.lib || exit /b 1
popd
copy /y cnf-starter.ini "%OUT%\mods\cnf-starter.ini" >nul
exit /b 0
