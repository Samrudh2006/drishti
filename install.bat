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

echo Installing Drishti and the vendored engine ...
python -m pip install --upgrade pip --quiet
python -m pip install -e . --quiet
if errorlevel 1 goto fail
echo Installing the multilingual speech model support ...
python -m pip install faster-whisper --quiet

echo.
echo Windows client: the upstream one, pinned and hash-checked
set "MSI=%TEMP%\Freefall-windows-x64.msi"
set "WANT=2ffaef857ce97a0719af6f79349a1a11cac9f1d2ec482842788fdda46cc37ab4"
where freefall-windows >nul 2>nul
if not errorlevel 1 (
  echo Already installed: the Windows client is on PATH.
  goto engine_done
)
echo Downloading the official Windows client ...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$u='https://github.com/walidboulanouar/freefall/releases/download/v0.2.0/Freefall-windows-x64.msi';" ^
  "Invoke-WebRequest -Uri $u -OutFile '%MSI%' -UseBasicParsing"
if not exist "%MSI%" (
  echo Could not download the client. Install it by hand from:
  echo   https://github.com/walidboulanouar/freefall/releases/tag/v0.2.0
  goto engine_done
)
for /f "skip=1 tokens=*" %%H in ('powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 '%MSI%').Hash"') do set "GOT=%%H"
if /I not "!GOT!"=="%WANT%" (
  echo The download does not match the published SHA256. Not installing it.
  echo   expected %WANT%
  echo   got      !GOT!
  del "%MSI%" >nul 2>nul
  goto engine_done
)
echo Checksum matches. Installing ...
msiexec /i "%MSI%" /qn /norestart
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
