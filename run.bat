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
set "CLIENT=%~dp0drishti-client.exe"
if not exist "%CLIENT%" (
  echo The Drishti client is not here. Run install.bat first.
  exit /b 1
)
echo Starting the screen client. First run is dry-run: it looks, it does not click.
"%CLIENT%" --url ws://127.0.0.1:8765/v1/session --mode dry-run %*
echo.
echo To let it act:  drishti-client.exe --url ws://127.0.0.1:8765/v1/session --mode drive
