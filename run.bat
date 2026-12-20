@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run install.bat first.
  exit /b 1
)
call ".venv\Scripts\activate.bat"
rem Where the client is, from the one file that says so. It is not beside this script:
rem install.bat runs the release's installer, and the installer is Inno Setup with
rem DefaultDirName={localappdata}\Programs\{#AppName} (packaging/drishti-installer.iss).
call "%~dp0scripts\client-location.bat"
echo Starting the Drishti brain on port 8765 ...
start "Drishti brain" /min cmd /c ".venv\Scripts\python -m drishti serve --port 8765"
timeout /t 3 >nul
if not exist "%DRISHTI_CLIENT_EXE%" (
  echo The frozen client is not on this machine. It is in one of these places, or not
  echo installed at all:
  echo   %DRISHTI_CLIENT_EXE%   ^(the installer^)
  echo   %~dp0drishti-client.exe   ^(a copy put in this checkout^)
  echo The brain is already running, so the Python client needs no exe:
  echo   .venv\Scripts\python -m drishti.client --url ws://127.0.0.1:8765/v1/session --mode dry-run
  exit /b 1
)
echo Starting the screen client. First run is dry-run: it looks, it does not click.
"%DRISHTI_CLIENT_EXE%" --url ws://127.0.0.1:8765/v1/session --mode dry-run %*
echo.
echo To let it act:  "%DRISHTI_CLIENT_EXE%" --url ws://127.0.0.1:8765/v1/session --mode drive
