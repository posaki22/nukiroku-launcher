@echo off
setlocal enabledelayedexpansion
rem ============================================================
rem  Build NukirokuLauncher.exe (single file, windowed).
rem
rem  Needs a "classic" Python install whose Tcl/Tk data exists
rem  as real folders on disk ( ...\tcl\tcl8.6 ).
rem  The new Install-Manager Python (zipfs) does NOT qualify:
rem  its Tcl library lives inside a zip (//zipfs:/lib/tcl/...),
rem  which PyInstaller cannot bundle.
rem  This script auto-picks the first qualifying Python among
rem  py -3.13 / py -3.12 / py -3.11 / python / py.
rem ============================================================
set PY=
for %%C in ("py -3.13" "py -3.12" "py -3.11" "python" "py") do (
  if not defined PY (
    %%~C --version >nul 2>&1
    if not errorlevel 1 (
      for /f "delims=" %%D in ('%%~C -c "import sys,os;print(sys.base_prefix if os.path.isdir(os.path.join(sys.base_prefix,'tcl','tcl8.6')) else '')" 2^>nul') do set BASE=%%D
      if defined BASE set PY=%%~C
    )
  )
)
if not defined PY (
  echo.
  echo [ERROR] No classic Python with on-disk Tcl/Tk was found.
  echo The Install-Manager Python ^(zipfs^) cannot be used for this build.
  echo.
  echo Install the classic Python 3.13 from python.org:
  echo   https://www.python.org/downloads/
  echo   -^> choose a 3.13 release -^> Files -^> "Windows installer (64-bit)"
  echo   ^(NOT the "Python Install Manager"^)
  echo During setup tick "Add python.exe to PATH", then run build.bat again.
  echo.
  pause
  exit /b 1
)
echo Using: %PY%  (base: %BASE%)
%PY% -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
  echo PyInstaller is not installed. Installing it now...
  %PY% -m pip install pyinstaller
)
rem Pillow is the launcher's one runtime dependency (JPEG
rem thumbnails in the link dialog). Install it like PyInstaller.
%PY% -c "import PIL" >nul 2>&1
if errorlevel 1 (
  echo Pillow is not installed. Installing it now...
  %PY% -m pip install pillow
)
set TCLDIR=%BASE%\tcl
set ADDDATA=--add-data "%TCLDIR%\tcl8.6;_tcl_data"
if exist "%TCLDIR%\tk8.6" set ADDDATA=%ADDDATA% --add-data "%TCLDIR%\tk8.6;_tk_data"
%PY% gen_icon.py
if errorlevel 1 goto :fail
rem --hidden-import PIL.* : PyInstaller's PIL hooks normally
rem collect Pillow (imported lazily inside functions here),
rem but the thumbnail path depends on it, so pin it explicitly.
%PY% -m PyInstaller --noconfirm --onefile --windowed --name NukirokuLauncher --icon icon.ico --hidden-import PIL.Image --hidden-import PIL.ImageTk %ADDDATA% nukiroku_launcher.py
if errorlevel 1 goto :fail
if not exist dist\NukirokuLauncher.exe goto :fail
echo.
echo Built: dist\NukirokuLauncher.exe
echo Next: run dist\NukirokuLauncher.exe - on first launch it
echo registers the nukiroku:// protocol by itself.
pause
exit /b 0
:fail
echo.
echo [ERROR] Build failed. The error above this line is the cause.
echo Send a screenshot of this window to Muse.
echo.
pause
exit /b 1
