@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run install.bat first.
  exit /b 1
)
call ".venv\Scripts\activate.bat"
echo Starting the Drishti brain on port 8765 ...
start "Drishti brain" /min cmd /c ".venv\Scripts\python -m drishti serve --port 8765"
timeout /t 3 >nul
where freefall-windows >nul 2>nul
if errorlevel 1 (
  echo The Windows client is not installed. Run install.bat, or point it by hand:
  echo   freefall-windows --brain ws://127.0.0.1:8765/v1/session
  exit /b 1
)
echo Starting the screen client. First run is dry-run: it looks, it does not click.
freefall-windows --brain ws://127.0.0.1:8765/v1/session --mode dry-run %*
echo.
echo To let it act:  freefall-windows --brain ws://127.0.0.1:8765/v1/session --mode background
