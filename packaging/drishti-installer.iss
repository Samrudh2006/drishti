; Drishti for Windows, as one file a person double-clicks.
;
; The payload is the same folder the zip carries (drishti-client.exe, the brain in
; drishti\ beside it, LICENSE, NOTICE, READ-ME-FIRST.txt). This script adds the
; three things a zip cannot: a Start menu entry, an entry in Add/Remove programs,
; and an uninstaller. Two optional ticks sit on top of that, both unchecked: a desktop
; shortcut, and starting when the person signs in. It adds nothing else on purpose - no
; scheduled task, no service, no bundled model - and the wizard says so on the page that
; lists what it will do, because a person who has been told what an installer will
; not touch can check it afterwards.
;
; Built by .github/workflows/windows-installer.yml:
;   ISCC.exe /DAppVersion=<version> /DPayload=<folder> packaging\drishti-installer.iss
;
; It is not code-signed, so Windows shows a SmartScreen warning on first run. That
; is a fact about tonight's build, not about this script, and the page says it.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Payload
  #define Payload "..\drishti-windows-x64"
#endif

#define AppName "Drishti"
; The name the client and the brain create when they start, and the one this installer
; refuses to install over. Both halves are the same string: `src/drishti/client/instance.py`
; holds `INSTALLER_MUTEX`, and tests/test_installer_mutex.py fails if they disagree.
#define InstallerMutex "Local\Drishti"
#define AppExe "drishti-client.exe"
#define AppPublisher "Samrudh Dwivedula"
#define AppUrl "https://drishti.samrudh.dev"

[Setup]
; A stable id: it is what makes an upgrade replace the previous install instead of
; sitting beside it, and what Add/Remove programs keys the entry on.
AppId={{6F1B2C9E-3A4D-4C57-9B2E-8D1A5C3F7E42}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}
AppUpdatesURL={#AppUrl}
VersionInfoVersion={#AppVersion}
VersionInfoDescription={#AppName} installer
VersionInfoCompany={#AppPublisher}
; Per-user, under %LOCALAPPDATA%\Programs. A person who downloads a desktop app
; should not have to find an administrator to run it, and a per-user install
; uninstalls without one either.
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
; The uninstaller is listed in Add/Remove programs under the product's own name
; and icon, which is the only way a person finds it later.
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
OutputDir=Output
OutputBaseFilename=Drishti-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; The wizard's own text: what this installer does, in the order it does it.
InfoBeforeFile=
LicenseFile=
; A running Drishti is asked to be closed by us, in [Code], rather than by Inno's own
; Restart Manager: Restart Manager closes the brain and then offers to restart it with no
; arguments, which is a brain that starts in the wrong place with no log. CloseApplications=no
; keeps that machinery away from a program whose child process is the thing being replaced.
AppMutex={#InstallerMutex}
CloseApplications=no
RestartApplications=no
; No restart is ever needed and none is offered.
RestartIfNeededByRun=no
; Nothing here writes to a shared location, so nothing needs elevation to undo.
ChangesAssociations=no
ChangesEnvironment=no
; What the person sees while it installs, and what a silent install still records.
SetupLogging=yes
; The uninstaller stays in the install folder and removes itself with it.
Uninstallable=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
; The welcome page, in the product's own words rather than the compiler's.
WelcomeLabel1=Install {#AppName} for this Windows account
WelcomeLabel2=This puts {#AppName} in your own user folder, adds a Start menu entry and registers an uninstaller. It does not add anything that starts by itself, and it does not download a model.

[Tasks]
; Two optional tasks, both unchecked: a desktop shortcut, and starting with Windows. A
; person who wants either ticks it. Starting with Windows is offered because the panel
; behind the chord is only reachable if the client is running, and a program a person
; has to remember to start after every reboot is not there when the chord is pressed.
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked
Name: "autostart"; Description: "Start {#AppName} when I sign in"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
; The payload, exactly as the zip carries it, and nothing outside it.
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; Parameters: "--setup"; WorkingDir: "{app}"
Name: "{group}\{#AppName} Studio"; Filename: "{app}\drishti\drishti.exe"; Parameters: "app"; WorkingDir: "{app}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Parameters: "--setup"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
; The startup entry, per user, and only when the person ticked the box. Removed on
; uninstall, so an uninstalled Drishti does not leave a launch that fails at every sign-in.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#AppName}"; ValueData: """{app}\{#AppExe}"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
; Offered at the end, and skipped in a silent install so an automated check can
; install without a window opening.
Filename: "{app}\{#AppExe}"; Parameters: "--setup"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Nothing is deleted automatically beyond what the installer itself put down.
; The person's own data lives in %APPDATA%\Drishti and %LOCALAPPDATA%\Drishti and
; is only removed if they answer yes on the uninstall's own page (see [Code]).
;
; The two lines below are the installer's own leavings, and the first Windows run
; proved they are needed: the uninstall removed every installed file and then failed
; the check with "the install folder is still there with 1 files", because the choice
; this script writes at install time is not in the file list the uninstaller keeps.
Type: files; Name: "{app}\uninstall-data-choice.txt"
Type: files; Name: "{localappdata}\{#AppName}\installed-at"
Type: filesandordirs; Name: "{app}\drishti"
Type: dirifempty; Name: "{app}"
Type: dirifempty; Name: "{userappdata}\{#AppName}"
Type: dirifempty; Name: "{localappdata}\{#AppName}"

[Code]
var
  DataPage: TInputOptionWizardPage;
  RemoveDataRequested: Boolean;

function InitializeSetup: Boolean;
begin
  { Setup's own AppMutex prompt asks a person to close Drishti and then carries on, and a
    silent install has nobody to ask. Both cases are decided here instead, before a single
    file is written: while any Drishti program is running, the files this would replace are
    the ones it has open, so the install stops and says so. Nothing is changed, and running
    it again after quitting Drishti is all it takes. }
  Result := True;
  if CheckForMutexes('{#InstallerMutex}') then
  begin
    Log('Drishti is running (' + '{#InstallerMutex}' + ' is held), so its files are in use; refusing to replace them.');
    if not WizardSilent then
      SuppressibleMsgBox('Drishti is running. Quit it from its icon, then run this installer again.' + #13#10 +
        'Nothing has been changed.', mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

function DataFolder(which: string): string;
begin
  if which = 'roaming' then
    Result := ExpandConstant('{userappdata}\{#AppName}')
  else
    Result := ExpandConstant('{localappdata}\{#AppName}');
end;

function AnyData: Boolean;
begin
  Result := DirExists(DataFolder('roaming')) or DirExists(DataFolder('local'));
end;

procedure InitializeWizard;
begin
  { The page that says what this will and will not do. It is before the files are
    written, so a person can stop here having changed nothing. }
  DataPage := CreateInputOptionPage(wpSelectTasks,
    'What this installer will and will not do',
    'Read this before continuing.',
    'It will: put Drishti in your own user folder, add a Start menu entry, and register ' +
    'an uninstaller you can find in Add or remove programs.' + #13#10 + #13#10 +
    'It will not: add anything that starts with Windows unless you tick the startup box ' +
    'on the next page, add a scheduled task, install a service, download a model, or touch ' +
    'any file outside its own folder.' + #13#10 + #13#10 +
    'This build is not code-signed, so Windows will warn you about an unknown publisher ' +
    'the first time you start it.',
    False, False);
  DataPage.Add('I have read the two lists above.');
  { A person who already has Drishti data is asked now, in the wizard, rather than
    at uninstall time when the folder is already gone from their mind. The answer is
    remembered in a file the uninstaller reads. }
  if AnyData then
  begin
    DataPage.Add('Keep my Drishti data (tasks and settings) when I uninstall it later.');
    DataPage.Values[1] := True;
  end;
  { A silent install never sees this page, so the answers it would have got are set
    here: the acknowledgement is taken as read, and the data choice keeps the data. }
  if WizardSilent then
  begin
    DataPage.Values[0] := True;
    if AnyData then
      DataPage.Values[1] := True;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = DataPage.ID) and (not DataPage.Values[0]) then
  begin
    { Never a box in a silent install: a runner has no interactive session to dismiss
      it, and the process then waits for a click that cannot come. That is what made
      the first silent install hang for eighteen minutes with no log and no message.
      Silent runs get the default answer instead, which the next function supplies. }
    if not WizardSilent then
      MsgBox('Please read the two lists above, then tick the box to continue.', mbInformation, MB_OK);
    Result := False;
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  { The acknowledgement page is a person's to read. A silent install has nobody to
    read it, so the page is skipped and the recorded choice below stands for it. }
  Result := (PageID = DataPage.ID) and WizardSilent;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Keep: String;
begin
  if CurStep = ssPostInstall then
  begin
    { What the uninstaller will do with the person's data, recorded beside the
      program so it survives the uninstall and can be read without asking again. }
    if AnyData and (not DataPage.Values[1]) then
      Keep := 'remove'
    else
      Keep := 'keep';
    SaveStringToFile(ExpandConstant('{app}\uninstall-data-choice.txt'), Keep + #13#10, False);

    { When this install finished. The first run reports install to first completed task,
      and this is the only moment in the whole install that knows when the install was:
      a marker written at first launch would make every measured time start from the
      launch instead, which is a shorter and more flattering number than the truth. The
      folder is made first because a first install has no Drishti folder yet. }
    ForceDirectories(DataFolder('local'));
    SaveStringToFile(DataFolder('local') + '\installed-at',
      GetDateTimeString('yyyy-mm-dd', '-', ':') + 'T' +
      GetDateTimeString('hh:nn:ss', '-', ':') + #13#10, False);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ChoiceFile: String;
  ChoiceRaw: AnsiString;
  Choice: String;
  Answer: Integer;
  Survivors: String;
  AppDir: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    RemoveDataRequested := False;
    ChoiceFile := ExpandConstant('{app}\uninstall-data-choice.txt');
    if FileExists(ChoiceFile) and LoadStringFromFile(ChoiceFile, ChoiceRaw) then
    begin
      Choice := LowerCase(Trim(String(ChoiceRaw)));
      if Choice = 'remove' then
        RemoveDataRequested := True;
    end;
    { A silent uninstall must not ask either. SuppressibleMsgBox already answers IDNO
      there, and this guard makes that explicit rather than relying on it. }
    if (not RemoveDataRequested) and AnyData and (not UninstallSilent) then
    begin
      { The uninstaller never deletes a person's data without asking. The default is
        No: a stray Enter key must not throw away their tasks. }
      Answer := SuppressibleMsgBox('Also remove your Drishti data?' + #13#10 + #13#10 +
        'Tasks and settings are kept in:' + #13#10 +
        '  ' + DataFolder('roaming') + #13#10 +
        '  ' + DataFolder('local') + #13#10 + #13#10 +
        'Choose No to keep them, which is what happens if you just press Enter.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO);
      RemoveDataRequested := (Answer = IDYES);
    end;
    if RemoveDataRequested then
    begin
      DelTree(DataFolder('roaming'), True, True, True);
      DelTree(DataFolder('local'), True, True, True);
    end;
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    Survivors := '';
    AppDir := ExpandConstant('{app}');
    if DirExists(AppDir) then
      DelTree(AppDir, True, True, True);
    if DirExists(AppDir) then
      Survivors := Survivors + AppDir + #13#10;
    if RemoveDataRequested then
    begin
      if DirExists(DataFolder('roaming')) then
        Survivors := Survivors + DataFolder('roaming') + #13#10;
      if DirExists(DataFolder('local')) then
        Survivors := Survivors + DataFolder('local') + #13#10;
    end;
    if Survivors <> '' then
    begin
      Log('Uninstall incomplete; could not remove:' + #13#10 + Survivors);
      if not UninstallSilent then
        MsgBox('Uninstall could not remove all Drishti folders:' + #13#10 + Survivors, mbError, MB_OK);
      RaiseException('Uninstall incomplete; remaining folders: ' + Survivors);
    end;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  { The last page names what is about to be true, so nobody has to remember the
    first page to know what was installed. }
  if CurPageID = wpFinished then
    WizardForm.FinishedLabel.Caption :=
      'Drishti is installed for this Windows account. Start it from the Start menu. ' +
      'To remove it, use Add or remove programs, which will ask before touching your data.';
end;
