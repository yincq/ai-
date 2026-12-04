@echo off
set "PS_FILE=%~dp0Adobe_Block.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Invoke-Expression ([System.IO.File]::ReadAllText($env:PS_FILE, [System.Text.Encoding]::UTF8))"
pause