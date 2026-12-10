@echo off
rem ============================================================
rem  Nukiroku PC-link launcher (experimental): register the
rem  nukiroku:// protocol for the CURRENT USER (HKCU, no admin
rem  rights needed). Run from the folder that contains
rem  NukirokuLauncher.exe (built by build.bat).
rem ============================================================
setlocal
set "EXE=%~dp0NukirokuLauncher.exe"
if not exist "%EXE%" (
  echo NukirokuLauncher.exe was not found next to this script.
  echo Run build.bat first, or edit the EXE path in this file.
  pause
  exit /b 1
)
reg add "HKCU\Software\Classes\nukiroku" /ve /d "URL:Nukiroku PC Link" /f >nul
reg add "HKCU\Software\Classes\nukiroku" /v "URL Protocol" /d "" /f >nul
reg add "HKCU\Software\Classes\nukiroku\DefaultIcon" /ve /d "%EXE%,0" /f >nul
reg add "HKCU\Software\Classes\nukiroku\shell\open\command" /ve /d "\"%EXE%\" \"%%1\"" /f >nul
echo Registered nukiroku:// to:
echo   %EXE%
echo Test it from a browser address bar:  nukiroku://launch/RJ123456
pause
