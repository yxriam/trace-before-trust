@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0auto-commit-prompt-lab.ps1"
set "TaskExit=%errorlevel%"
echo.
if not "%TaskExit%"=="0" echo Audit stopped. Read the error above. No force push or reset was run.
pause
exit /b %TaskExit%
