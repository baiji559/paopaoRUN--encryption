@echo off
set "TEMP=E:\AndroidLab\Xiaobudian\temp"
set "TMP=E:\AndroidLab\Xiaobudian\temp"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run-controller.ps1" -Mode Preview
pause
