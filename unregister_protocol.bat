@echo off
rem Remove the nukiroku:// protocol registration for the current user.
reg delete "HKCU\Software\Classes\nukiroku" /f
echo Unregistered nukiroku://
pause
