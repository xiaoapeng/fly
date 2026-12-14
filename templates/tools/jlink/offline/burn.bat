@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "fly_powershell=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if exist "%fly_powershell%" if exist "%~dp0jlink-offline.ps1" goto run
echo J-Link launcher setup failed. Extract the complete package and use Windows with Windows PowerShell installed. 1>&2
set "fly_nowait="
for %%A in (%*) do if /i "%%~A"=="--nowait" set "fly_nowait=1"
if not defined fly_nowait pause
exit /b 1

:run
"%fly_powershell%" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0jlink-offline.ps1" burn %*
exit /b %errorlevel%
