@echo off
REM ASCII only. cmd.exe reads .cmd files in the OEM codepage (936 on a Chinese
REM Windows), so non-ASCII here becomes mojibake. All user-facing text lives in
REM the PowerShell scripts, which are UTF-8 with BOM.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\library-manager.ps1"
