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
rem The Windows element reader is the `uia` extra (uiautomation). A plain `-e .`
rem installs a client that captures the screen and cannot name a single control, and
rem the sentence a person then meets is "install the 'uia' extra" - from a script
rem whose whole job was to install what the documented path needs.
python -m pip install -e ".[uia]" --quiet
if errorlevel 1 goto fail
echo Installing the multilingual speech model support ...
python -m pip install faster-whisper --quiet

echo.
echo Windows client: ours, from the newest release, hash-checked
rem The client is unpacked with the brain it starts beside it, so it stays in its own
rem folder: a client moved away from `drishti\drishti.exe` has no brain to talk to.
rem Where the client goes is defined once, in scripts\client-location.bat, so this
rem script and run.bat cannot drift apart again.
call "%~dp0scripts\client-location.bat"
if exist "%DRISHTI_CLIENT_EXE%" (
  echo Already here: %DRISHTI_CLIENT_EXE%
  goto engine_done
)
rem The release is named by "latest" rather than by a tag: a tag written into this file
rem is a tag that goes stale the moment a release is cut, and a stale tag here hands a
rem person a build that was superseded. The hash is the published one for that same
rem file, so what is checked and what is downloaded are always the same release.
set "BASE=https://github.com/Samrudh2006/drishti/releases/latest/download"
rem The zip this used to fetch is not published by every release - v0.1.4 publishes the
rem installer alone - so the name is read from the release rather than written here. A name
rem written here is a name that 404s the first time a release is cut differently, and it
rem 404s silently: the download fails, the script falls back, and the automated path is dead
rem on the one release we point people at.
set "ASSET="
for /f "usebackq tokens=*" %%A in (`powershell -NoProfile -Command "(Invoke-RestMethod 'https://api.github.com/repos/Samrudh2006/drishti/releases/latest').assets | Where-Object { $_.name -like '*-setup.exe' } | Select-Object -First 1 -ExpandProperty name"`) do if not defined ASSET set "ASSET=%%A"
if not defined ASSET (
  echo The newest release publishes no installer. Get the client by hand from:
  echo   https://github.com/Samrudh2006/drishti/releases
  goto engine_done
)
set "ZIP=%~dp0%ASSET%"
set "SHA=%~dp0%ASSET%.sha256"
echo Downloading %ASSET% ...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Invoke-WebRequest -Uri '%BASE%/%ASSET%' -OutFile '%ZIP%' -UseBasicParsing;" ^
  "Invoke-WebRequest -Uri '%BASE%/%ASSET%.sha256' -OutFile '%SHA%' -UseBasicParsing"
if not exist "%ZIP%" (
  echo Could not download %ASSET%. Get the client by hand from:
  echo   https://github.com/Samrudh2006/drishti/releases
  goto engine_done
)
if not exist "%SHA%" (
  echo The published SHA256 for %ASSET% did not download, so nothing is installed.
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
echo Checksum matches the published one: %ASSET%
rem The release publishes an installer rather than a zip, so this installs rather than
rem unpacks. It is the same program the README tells a person to run by hand, with the same
rem hash checked before it starts: the automated path and the manual one now install the same
rem thing, which they did not before.
echo Installing Drishti from %ASSET% ...
start /wait "" "%ZIP%" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
if errorlevel 1 (
  echo The installer exited with %errorlevel%. Run it yourself from:
  echo   %ZIP%
  goto engine_done
)
echo Installed. Start Drishti from the Start menu.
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
