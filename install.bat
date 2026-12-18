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
echo Windows client: ours, from the newest release, hash-checked
rem The client is unpacked with the brain it starts beside it, so it stays in its own
rem folder: a client moved away from `drishti\drishti.exe` has no brain to talk to.
set "CLIENT=%~dp0drishti-windows-x64\drishti-client.exe"
if exist "%CLIENT%" (
  echo Already here: %CLIENT%
  goto engine_done
)
if exist "%~dp0drishti-client.exe" (
  echo Already here: %~dp0drishti-client.exe
  goto engine_done
)
rem The release is named by "latest" rather than by a tag: a tag written into this file
rem is a tag that goes stale the moment a release is cut, and a stale tag here hands a
rem person a build that was superseded. The hash is the published one for that same
rem file, so what is checked and what is downloaded are always the same release.
set "BASE=https://github.com/Samrudh2006/drishti/releases/latest/download"
set "ZIP=%~dp0drishti-windows-x64.zip"
set "SHA=%~dp0drishti-windows-x64.zip.sha256"
echo Downloading drishti-windows-x64.zip ...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Invoke-WebRequest -Uri '%BASE%/drishti-windows-x64.zip' -OutFile '%ZIP%' -UseBasicParsing;" ^
  "Invoke-WebRequest -Uri '%BASE%/drishti-windows-x64.zip.sha256' -OutFile '%SHA%' -UseBasicParsing"
if not exist "%ZIP%" (
  echo Could not download the zip. Get the client by hand from:
  echo   https://github.com/Samrudh2006/drishti/releases
  goto engine_done
)
if not exist "%SHA%" (
  echo The published SHA256 for the zip did not download, so nothing is unpacked.
  echo Get the client by hand from:
  echo   https://github.com/Samrudh2006/drishti/releases
  del "%ZIP%" >nul 2>nul
  goto engine_done
)
set "WANT="
for /f "usebackq tokens=1" %%H in ("%SHA%") do if not defined WANT set "WANT=%%H"
set "GOT="
for /f "skip=1 tokens=*" %%H in ('powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 '%ZIP%').Hash"') do if not defined GOT set "GOT=%%H"
if /I not "!GOT!"=="!WANT!" (
  echo The download does not match the published SHA256. Not keeping it.
  echo   expected !WANT!
  echo   got      !GOT!
  del "%ZIP%" >nul 2>nul
  del "%SHA%" >nul 2>nul
  goto engine_done
)
echo Checksum matches the published one: %ZIP%
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Expand-Archive -Path '%ZIP%' -DestinationPath '%~dp0' -Force"
if not exist "%CLIENT%" (
  echo The zip unpacked but it held no drishti-client.exe. Get the client by hand from:
  echo   https://github.com/Samrudh2006/drishti/releases
  goto engine_done
)
echo Client unpacked from the verified zip: %CLIENT% ^(its brain is in the same folder^)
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
