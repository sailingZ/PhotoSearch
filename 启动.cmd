@echo off
REM Kept ASCII on purpose: cmd.exe reads .cmd files in the OEM codepage (936 on a
REM Chinese Windows), so non-ASCII here would be mojibake. All user-facing text
REM lives in the PowerShell scripts, which are UTF-8 with BOM.
REM
REM -ExecutionPolicy Bypass matters: a default Windows install is set to
REM Restricted and would refuse to run these scripts at all.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\start-all.ps1"
if errorlevel 1 pause
