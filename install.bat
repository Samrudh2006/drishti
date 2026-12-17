@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
echo == Drishti for Windows ==
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo Python 3.11 or newer is required, and none is on PATH.
  echo   winget install -e --id Python.Python.3.12
  exit /b 1
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
  echo This Python is older than 3.11.
  echo   winget install -e --id Python.Python.3.12
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating the virtual environment in .venv ...
  python -m venv .venv
  if errorlevel 1 goto fail
)
call ".venv\Scripts\activate.bat"

echo Installing Drishti ...
python -m pip install --upgrade pip --quiet
python -m pip install -e . --quiet
if errorlevel 1 goto fail
echo Installing the multilingual speech model support ...
python -m pip install faster-whisper --quiet

echo.
echo Windows client: ours, from this project's release, hash-checked
set "CLIENT=%~dp0drishti-client.exe"
if exist "%CLIENT%" (
  echo Already here: %CLIENT%
  goto engine_done
)
if not exist "%~dp0packaging\client.sha256" (
  echo The published SHA256 is missing ^(packaging\client.sha256^), so nothing is downloaded.
  echo Get the client by hand from:
  echo   https://github.com/Samrudh2006/drishti/releases
  goto engine_done
)
set "WANT="
for /f "usebackq tokens=1" %%H in ("%~dp0packaging\client.sha256") do if not defined WANT set "WANT=%%H"
echo Downloading drishti-client.exe ...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$u='https://github.com/Samrudh2006/drishti/releases/download/v0.1.0/drishti-client.exe';" ^
  "Invoke-WebRequest -Uri $u -OutFile '%CLIENT%' -UseBasicParsing"
if not exist "%CLIENT%" (
  echo Could not download the client. Get it by hand from:
  echo   https://github.com/Samrudh2006/drishti/releases
  goto engine_done
)
set "GOT="
for /f "skip=1 tokens=*" %%H in ('powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 '%CLIENT%').Hash"') do if not defined GOT set "GOT=%%H"
if /I not "!GOT!"=="!WANT!" (
  echo The download does not match the published SHA256. Not keeping it.
  echo   expected !WANT!
  echo   got      !GOT!
  del "%CLIENT%" >nul 2>nul
  goto engine_done
)
echo Checksum matches: %CLIENT%
:engine_done

echo.
echo Checking Ollama ...
python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:11434/api/version', timeout=2); print('Ollama is running.')" 2>nul
if errorlevel 1 (
  echo Ollama is not running. Install it once, then start it:
  echo   winget install -e --id Ollama.Ollama
)

echo.
echo == doctor ==
python -m drishti doctor
echo.
echo Next: run.bat
exit /b 0

:fail
echo.
echo The install stopped with an error. Copy the last lines above when asking for help.
exit /b 1
