@echo off
rem Where the Windows client lives, defined once.
rem
rem Two scripts used to disagree about this, and the disagreement was the bug:
rem install.bat downloads the release's installer, which is Inno Setup with
rem DefaultDirName={localappdata}\Programs\{#AppName} and AppExe drishti-client.exe
rem (packaging/drishti-installer.iss), so the client lands in
rem %LOCALAPPDATA%\Programs\Drishti. run.bat looked for it beside itself in the
rem checkout and told a person who had just installed successfully
rem "The Drishti client is not here. Run install.bat first." - a sentence that names
rem the wrong cause and sends them to redo work they already did.
rem
rem The Python client is a third place the same program can be started from, and it
rem needs no frozen exe at all: `python -m drishti.client`. run.bat names it when no
rem exe is found, because a checkout with no downloaded client is a normal state.
rem
rem tests/test_windows_scripts.py reads this file and the installer script and fails
rem if the folder here and DefaultDirName there stop agreeing.
set "DRISHTI_CLIENT_DIR=%LOCALAPPDATA%\Programs\Drishti"
set "DRISHTI_CLIENT_EXE=%DRISHTI_CLIENT_DIR%\drishti-client.exe"
rem A frozen client placed in the checkout by hand keeps working, and it wins because
rem that is the copy the person can see. %~dp0 is scripts\, so %~dp0.. is the root.
if exist "%~dp0..\drishti-client.exe" set "DRISHTI_CLIENT_EXE=%~dp0..\drishti-client.exe"
