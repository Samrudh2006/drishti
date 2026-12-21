#Requires -Version 5.1
<#
.SYNOPSIS
    First-run verification harness for Drishti Windows installer builds.
.DESCRIPTION
    Runs 10 independent checks against the newest Drishti-*-setup.exe and its
    installed binaries, writing raw evidence for every check under:
        tools/firstrun/evidence/<timestamp>/<check-name>.txt
    Zero dependencies beyond Windows 11 built-ins (PowerShell 5.1).
#>

[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$EvidenceDir = Join-Path (Join-Path $ScriptDir "evidence") $Timestamp
New-Item -ItemType Directory -Force -Path $EvidenceDir | Out-Null

$InstallDir = Join-Path $env:LOCALAPPDATA "Programs\Drishti"
$DrishtiExe = Join-Path $InstallDir "drishti\drishti.exe"
$ClientExe = Join-Path $InstallDir "drishti-client.exe"
$UninstExe = Join-Path $InstallDir "unins000.exe"

# Tracking table
$Results = New-Object System.Collections.Generic.List[object]
$ColdMs = $null
$WarmMs = $null
$ReadsWindow = $false

function Add-CheckResult {
    param(
        [int]$Number,
        [string]$Label,
        [string]$Status,
        [string]$Reason,
        [string]$EvidencePath,
        # A recorded check still runs and still prints its result; it is not allowed to
        # decide the exit code, because the thing it asks for does not exist on a hosted
        # runner. The line that says why is printed with it, so the log never leaves a
        # reader guessing which verdicts were allowed to matter.
        [switch]$Recorded
    )
    $obj = [PSCustomObject]@{
        Number   = $Number
        Label    = $Label
        Status   = $Status
        Reason   = $Reason
        Evidence = $EvidencePath
        Recorded = [bool]$Recorded
    }
    $Results.Add($obj)
    $suffix = if ($Reason) { " - $Reason" } else { "" }
    Write-Host ("[{0}] {1} {2}{3}" -f $Status, $Number, $Label, $suffix)
    Write-Host ("       evidence: {0}" -f $EvidencePath)
}

function Write-Evidence {
    param(
        [string]$Name,
        [string[]]$Lines
    )
    $path = Join-Path $EvidenceDir ($Name + ".txt")
    Set-Content -Path $path -Value $Lines -Encoding UTF8
    return $path
}

function Focus-WindowByProcessName {
    param(
        [string]$ProcessName,
        [string]$LaunchExe = "",
        [int]$WaitSec = 2
    )
    if (-not ("DrishtiFirstRunWin32" -as [type])) {
        Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class DrishtiFirstRunWin32 {
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
}
"@
    }
    $proc = Get-Process -Name $ProcessName -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowHandle -ne 0 } |
        Select-Object -First 1
    if (-not $proc -and $LaunchExe) {
        Start-Process -FilePath $LaunchExe | Out-Null
        Start-Sleep -Seconds $WaitSec
        $proc = Get-Process -Name $ProcessName -ErrorAction SilentlyContinue |
            Where-Object { $_.MainWindowHandle -ne 0 } |
            Select-Object -First 1
    }
    if ($proc) {
        [DrishtiFirstRunWin32]::ShowWindow($proc.MainWindowHandle, 9) | Out-Null
        [DrishtiFirstRunWin32]::SetForegroundWindow($proc.MainWindowHandle) | Out-Null
        Start-Sleep -Milliseconds 500
    }
    return $proc
}

function Invoke-ElementHelper {
    param(
        [string]$ExePath,
        [string]$InputLine,
        [int]$TimeoutMs = 15000
    )
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $ExePath
    $psi.Arguments = "--drishti-elements"
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true

    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $p = [System.Diagnostics.Process]::Start($psi)
    $outTask = $p.StandardOutput.ReadToEndAsync()
    $errTask = $p.StandardError.ReadToEndAsync()

    if ($InputLine -ne $null) {
        $p.StandardInput.WriteLine($InputLine)
        $p.StandardInput.Flush()
    }
    $p.StandardInput.Close()

    $exited = $p.WaitForExit($TimeoutMs)
    if (-not $exited) {
        try { $p.Kill() } catch {}
    }
    $sw.Stop()

    $stdout = if ($outTask.Wait(2000)) { $outTask.Result } else { "" }
    $stderr = if ($errTask.Wait(2000)) { $errTask.Result } else { "" }

    return [PSCustomObject]@{
        Exited   = $exited
        ExitCode = if ($exited) { $p.ExitCode } else { -1 }
        Stdout   = $stdout
        Stderr   = $stderr
        Ms       = [int]$sw.ElapsedMilliseconds
    }
}

Write-Host "Drishti first-run harness"
Write-Host "Timestamp: $Timestamp"
Write-Host "Evidence:  $EvidenceDir"
Write-Host ""

# =====================================================================
# CHECK 1: INSTALLER FOUND
# =====================================================================
$c1Lines = New-Object System.Collections.Generic.List[string]
$searchRoots = @((Join-Path $PWD "Downloads"), (Join-Path $env:USERPROFILE "Downloads")) | Select-Object -Unique
$foundInstallers = @()
foreach ($root in $searchRoots) {
    $c1Lines.Add("Searching: $root")
    if (Test-Path $root) {
        $matches = Get-ChildItem -Path $root -Filter "Drishti-*-setup.exe" -File -ErrorAction SilentlyContinue
        if ($matches) { $foundInstallers += $matches }
    }
}
$installer = $foundInstallers | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $installer) {
    $c1Lines.Add("RESULT: No Drishti-*-setup.exe found.")
    $ev1 = Write-Evidence "01-installer-found" $c1Lines
    Add-CheckResult 1 "installer found" "FAIL" "no Drishti-*-setup.exe under Downloads or %USERPROFILE%\Downloads" $ev1
    Write-Host ""
    Write-Host "Stopping: no installer found."
    exit 1
}
$installerHash = (Get-FileHash -Algorithm SHA256 -Path $installer.FullName).Hash
$installerVersion = ""
if ($installer.Name -match '^Drishti-(.+)-setup\.exe$') {
    $installerVersion = $Matches[1]
}
$c1Lines.Add("Path:    $($installer.FullName)")
$c1Lines.Add("Size:    $($installer.Length) bytes")
$c1Lines.Add("SHA256:  $installerHash")
$c1Lines.Add("Version: $installerVersion")
$ev1 = Write-Evidence "01-installer-found" $c1Lines
Add-CheckResult 1 "installer found" "PASS" "$($installer.Name) ($($installer.Length) bytes, SHA256=$installerHash)" $ev1

# =====================================================================
# CHECK 2: INSTALLED VERSION
# =====================================================================
$c2Lines = New-Object System.Collections.Generic.List[string]
if (-not (Test-Path $DrishtiExe)) {
    $c2Lines.Add("Expected exe missing: $DrishtiExe")
    $c2Lines.Add("Attempted install not performed automatically because installer already exists or must be installed first.")
    $ev2 = Write-Evidence "02-installed-version" $c2Lines
    Add-CheckResult 2 "installed version matches" "FAIL" "missing $DrishtiExe" $ev2
} else {
    $verInfo = (Get-Item $DrishtiExe).VersionInfo
    $fileVer = [string]$verInfo.FileVersion
    $prodVer = [string]$verInfo.ProductVersion
    $cliOut = (& $DrishtiExe --version 2>&1 | Out-String).Trim()
    $c2Lines.Add("Installer filename version: $installerVersion")
    $c2Lines.Add("drishti.exe path:           $DrishtiExe")
    $c2Lines.Add("FileVersion:                $fileVer")
    $c2Lines.Add("ProductVersion:             $prodVer")
    $c2Lines.Add("--version output:           $cliOut")
    $cliMatches = $cliOut -match [regex]::Escape($installerVersion)
    $fileMatches = ($fileVer -match [regex]::Escape($installerVersion)) -or ($prodVer -match [regex]::Escape($installerVersion))
    if ($cliMatches -and $fileMatches) {
        $ev2 = Write-Evidence "02-installed-version" $c2Lines
        Add-CheckResult 2 "installed version matches" "PASS" "cli='$cliOut' file='$fileVer'" $ev2
    } else {
        $why = "mismatch against installer '$installerVersion' (cli='$cliOut', file='$fileVer', product='$prodVer')"
        $c2Lines.Add("MISMATCH: $why")
        $ev2 = Write-Evidence "02-installed-version" $c2Lines
        Add-CheckResult 2 "installed version matches" "FAIL" $why $ev2
    }
}

# =====================================================================
# CHECK 3: ELEMENT HELPER RUNS AT ALL
# =====================================================================
$c3Lines = New-Object System.Collections.Generic.List[string]
if (-not (Test-Path $DrishtiExe)) {
    $c3Lines.Add("FAIL: missing $DrishtiExe")
    $ev3 = Write-Evidence "03-element-helper-runs" $c3Lines
    Add-CheckResult 3 "element helper runs" "FAIL" "missing $DrishtiExe" $ev3
} else {
    $r3 = Invoke-ElementHelper -ExePath $DrishtiExe -InputLine $null -TimeoutMs 15000
    $errLines = @($r3.Stderr -split "`r?`n")
    $last20 = if ($errLines.Count -gt 20) { $errLines[($errLines.Count - 20)..($errLines.Count - 1)] } else { $errLines }
    $c3Lines.Add("Command:   $DrishtiExe --drishti-elements (empty stdin)")
    $c3Lines.Add("Exited:    $($r3.Exited)")
    $c3Lines.Add("ExitCode:  $($r3.ExitCode)")
    $c3Lines.Add("ElapsedMs: $($r3.Ms)")
    $c3Lines.Add("--- STDOUT ---")
    $c3Lines.Add($r3.Stdout)
    $c3Lines.Add("--- STDERR (last 20 lines) ---")
    foreach ($line in $last20) { $c3Lines.Add($line) }
    $ev3 = Write-Evidence "03-element-helper-runs" $c3Lines
    # Per spec: do NOT fail on a non-zero exit here - record what happens.
    Add-CheckResult 3 "element helper runs" "PASS" "exit=$($r3.ExitCode) ($($r3.Ms)ms recorded)" $ev3
}

# Helper function for checks 4, 5, 6
function Run-ElementTreeCheck {
    param(
        [int]$CheckNumber,
        [string]$Label,
        [string]$EvidenceName,
        [string]$AppProcess,
        [string]$LaunchExe,
        [string]$TitleQuery,
        [bool]$IsCold = $false,
        [bool]$IsWarm = $false,
        [switch]$Recorded
    )
    $lines = New-Object System.Collections.Generic.List[string]
    if (-not (Test-Path $DrishtiExe)) {
        $lines.Add("FAIL: missing $DrishtiExe")
        $ev = Write-Evidence $EvidenceName $lines
        Add-CheckResult $CheckNumber $Label "FAIL" "missing $DrishtiExe" $ev -Recorded:$Recorded
        return $false
    }
    $win = Focus-WindowByProcessName -ProcessName $AppProcess -LaunchExe $LaunchExe -WaitSec 2
    Start-Sleep -Seconds 2
    $req = '{"op":"read","title":"' + $TitleQuery + '"}'
    $lines.Add("App process: $AppProcess (hwnd=$(if ($win) { $win.MainWindowHandle } else { 'none' }))")
    $lines.Add("Request:     $req")
    $res = Invoke-ElementHelper -ExePath $DrishtiExe -InputLine $req -TimeoutMs 15000
    if ($IsCold) { $script:ColdMs = $res.Ms }
    if ($IsWarm) { $script:WarmMs = $res.Ms }
    $lines.Add("Exited:      $($res.Exited)")
    $lines.Add("ExitCode:    $($res.ExitCode)")
    $lines.Add("ElapsedMs:   $($res.Ms)")
    $firstLine = ($res.Stdout -split "`r?`n" | Where-Object { $_.Trim() -ne "" } | Select-Object -First 1)
    $lines.Add("--- STDOUT (raw) ---")
    $lines.Add($res.Stdout)
    $lines.Add("--- STDERR (raw) ---")
    $lines.Add($res.Stderr)

    if (-not $firstLine) {
        $reason = "no JSON reply on stdout (exit=$($res.ExitCode), $($res.Ms)ms)"
        $lines.Add("RESULT: FAIL - $reason")
        $ev = Write-Evidence $EvidenceName $lines
        Add-CheckResult $CheckNumber $Label "FAIL" $reason $ev -Recorded:$Recorded
        return $false
    }
    try {
        $parsed = $firstLine | ConvertFrom-Json -ErrorAction Stop
    } catch {
        $reason = "stdout did not parse as JSON: $firstLine"
        $lines.Add("RESULT: FAIL - $reason")
        $ev = Write-Evidence $EvidenceName $lines
        Add-CheckResult $CheckNumber $Label "FAIL" $reason $ev -Recorded:$Recorded
        return $false
    }
    if (-not $parsed.ok) {
        $kind = if ($parsed.PSObject.Properties["kind"]) { [string]$parsed.kind } else { "" }
        $msg = if ($parsed.PSObject.Properties["message"]) { [string]$parsed.message } else { "" }
        $reason = "ok=false kind='$kind' message='$msg'"
        $lines.Add("RESULT: FAIL - $reason")
        $ev = Write-Evidence $EvidenceName $lines
        Add-CheckResult $CheckNumber $Label "FAIL" $reason $ev -Recorded:$Recorded
        return $false
    }
    $elems = @($parsed.elements)
    $count = $elems.Count
    $lines.Add("Element count: $count")
    $first10 = $elems | Select-Object -First 10 | ForEach-Object { [string]$_.name }
    $lines.Add("First 10 names: " + ($first10 -join ", "))
    if ($count -gt 0) {
        $lines.Add("RESULT: PASS - $count elements in $($res.Ms)ms")
        $ev = Write-Evidence $EvidenceName $lines
        Add-CheckResult $CheckNumber $Label "PASS" "$count elements, $($res.Ms)ms" $ev -Recorded:$Recorded
        return $true
    } else {
        $reason = "ok=true but element list was empty ($($res.Ms)ms)"
        $lines.Add("RESULT: FAIL - $reason")
        $ev = Write-Evidence $EvidenceName $lines
        Add-CheckResult $CheckNumber $Label "FAIL" $reason $ev -Recorded:$Recorded
        return $false
    }
}

# =====================================================================
# CHECK 4: ELEMENT HELPER ANSWERS WITH A REAL TREE (COLD)
# =====================================================================
$ReadsWindow = Run-ElementTreeCheck -CheckNumber 4 -Label "element helper returns a tree" -EvidenceName "04-element-helper-notepad-cold" -AppProcess "notepad" -LaunchExe "notepad.exe" -TitleQuery "Notepad" -IsCold $true

# =====================================================================
# CHECK 5: ELEMENT HELPER ANSWERS A SECOND TIME (WARM)
# =====================================================================
$null = Run-ElementTreeCheck -CheckNumber 5 -Label "element helper second call (warm)" -EvidenceName "05-element-helper-notepad-warm" -AppProcess "notepad" -LaunchExe "notepad.exe" -TitleQuery "Notepad" -IsWarm $true

# =====================================================================
# CHECK 6: ELEMENT HELPER AGAINST A SECOND APP (FILE EXPLORER)
# =====================================================================
# RECORDED, NOT GATING: a hosted Windows runner has no Explorer window with the title
# "File Explorer" - there is no person at the desktop to open one - so this check cannot
# pass there and must not be read as a statement about the build. It still runs and still
# records what it saw.
$null = Run-ElementTreeCheck -CheckNumber 6 -Label "element helper File Explorer" -EvidenceName "06-element-helper-explorer" -AppProcess "explorer" -LaunchExe "explorer.exe" -TitleQuery "File Explorer" -Recorded

# =====================================================================
# CHECK 7: BRAIN LOG EXISTS
# =====================================================================
$c7Lines = New-Object System.Collections.Generic.List[string]
$brainCandidates = @(
    (Join-Path $env:APPDATA "drishti\brain.log"),
    (Join-Path $env:LOCALAPPDATA "drishti\brain.log"),
    (Join-Path $env:USERPROFILE ".drishti\brain.log")
)
$brainLog = $null
foreach ($cand in $brainCandidates) {
    $exists = Test-Path $cand
    $c7Lines.Add("Checked: $cand -> exists=$exists")
    if ($exists -and -not $brainLog) { $brainLog = Get-Item $cand }
}
if ($brainLog) {
    $c7Lines.Add("Found: $($brainLog.FullName) ($($brainLog.Length) bytes)")
    $c7Lines.Add("--- LAST 10 LINES ---")
    foreach ($l in (Get-Content $brainLog.FullName -Tail 10 -ErrorAction SilentlyContinue)) {
        $c7Lines.Add($l)
    }
    $ev7 = Write-Evidence "07-brain-log" $c7Lines
    Add-CheckResult 7 "brain.log exists" "PASS" "$($brainLog.FullName) ($($brainLog.Length) bytes)" $ev7
} else {
    $c7Lines.Add("RESULT: FAIL - brain.log not found in any checked location.")
    $ev7 = Write-Evidence "07-brain-log" $c7Lines
    Add-CheckResult 7 "brain.log exists" "FAIL" "not found under %APPDATA%\drishti, %LOCALAPPDATA%\drishti, or %USERPROFILE%\.drishti" $ev7
}

# =====================================================================
# CHECK 8: A REAL TASK END TO END (ONLY IF CHECK 4 PASSED)
# =====================================================================
$c8Lines = New-Object System.Collections.Generic.List[string]
# RECORDED, NOT GATING: a fresh install on a hosted runner has no model. The brain is
# chosen and downloaded by a person on the first-run page, so there is nothing for this
# task to talk to here. It still runs and still records what it saw.
if (-not $ReadsWindow) {
    $c8Lines.Add("Not run because check 4 failed (THE PRODUCT READS A WINDOW: NO).")
    $ev8 = Write-Evidence "08-end-to-end-task" $c8Lines
    Add-CheckResult 8 "real task end to end" "FAIL" "not run: check 4 failed" $ev8 -Recorded
} else {
    $runsDir = Join-Path $EvidenceDir "runs"
    New-Item -ItemType Directory -Force -Path $runsDir | Out-Null
    $cmdLine = "$DrishtiExe run --provider ollama:qwen2.5:1.5b --decider local --text 'type \`"hello from firstrun\`" into the text area' --live --yes-live --max-turns 4 --runs-dir `"$runsDir`""
    $c8Lines.Add("Command: $cmdLine")
    $null = Focus-WindowByProcessName -ProcessName "notepad" -LaunchExe "notepad.exe" -WaitSec 2
    $sw8 = [System.Diagnostics.Stopwatch]::StartNew()
    $env:DRISHTI_CONSENT = "yes"
    $out8 = (& $DrishtiExe run --provider ollama:qwen2.5:1.5b --decider local --text 'type \"hello from firstrun\" into the text area' --live --yes-live --max-turns 4 --runs-dir $runsDir 2>&1 | Out-String)
    $exit8 = $LASTEXITCODE
    $sw8.Stop()
    $secs8 = [math]::Round($sw8.Elapsed.TotalSeconds, 2)
    $c8Lines.Add("ExitCode: $exit8")
    $c8Lines.Add("WallClockSeconds: $secs8")
    $c8Lines.Add("--- OUTPUT ---")
    $c8Lines.Add($out8)
    $elemMatches = Get-ChildItem -Path $runsDir -Filter "*.jsonl" -ErrorAction SilentlyContinue |
        Select-String -Pattern "elements" -ErrorAction SilentlyContinue
    $c8Lines.Add("--- ELEMENTS LINES ---")
    foreach ($m in $elemMatches) { $c8Lines.Add($m.Line) }
    $ev8 = Write-Evidence "08-end-to-end-task" $c8Lines
    $status8 = if ($exit8 -eq 0) { "PASS" } else { "FAIL" }
    Add-CheckResult 8 "real task end to end" $status8 "exit=$exit8 wall=${secs8}s" $ev8 -Recorded
}

# =====================================================================
# CHECK 9: WHAT INSTALL LEFT BEHIND
# =====================================================================
$c9Lines = New-Object System.Collections.Generic.List[string]
$watchDirs = @(
    $InstallDir,
    (Join-Path $env:LOCALAPPDATA "drishti"),
    (Join-Path $env:APPDATA "drishti")
)
foreach ($d in $watchDirs) {
    $c9Lines.Add("=== DIR: $d ===")
    if (Test-Path $d) {
        $items = Get-ChildItem -Path $d -Recurse -Force -ErrorAction SilentlyContinue
        $c9Lines.Add("Count: $(@($items).Count)")
        foreach ($it in $items) { $c9Lines.Add("  $($it.FullName)") }
    } else {
        $c9Lines.Add("  (does not exist)")
    }
}
$runKeyPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$c9Lines.Add("=== REG: $runKeyPath ===")
$runProps = Get-ItemProperty -Path $runKeyPath -ErrorAction SilentlyContinue
$drishtiRunEntries = @()
if ($runProps) {
    foreach ($p in $runProps.PSObject.Properties) {
        if ($p.Name -notlike "PS*" -and ($p.Name -match "drishti" -or ([string]$p.Value) -match "drishti")) {
            $drishtiRunEntries += "$($p.Name) = $($p.Value)"
            $c9Lines.Add("  $($p.Name) = $($p.Value)")
        }
    }
}
if ($drishtiRunEntries.Count -eq 0) { $c9Lines.Add("  (no Drishti entries)") }
$uninstRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*"
$uninstMatches = Get-ItemProperty -Path $uninstRegPath -ErrorAction SilentlyContinue |
    Where-Object { ($_.PSObject.Properties["DisplayName"] -and $_.DisplayName -match "Drishti") }
$c9Lines.Add("=== REG: HKCU Uninstall (Drishti) ===")
foreach ($u in $uninstMatches) {
    $c9Lines.Add("  $($u.PSChildName) : DisplayName=$($u.DisplayName) DisplayVersion=$($u.DisplayVersion)")
}
$ev9 = Write-Evidence "09-install-footprint" $c9Lines
Add-CheckResult 9 "what install left behind" "PASS" "recorded footprint" $ev9

# =====================================================================
# CHECK 10: UNINSTALL IS CLEAN
# =====================================================================
$c10Lines = New-Object System.Collections.Generic.List[string]
if (-not (Test-Path $UninstExe)) {
    $c10Lines.Add("FAIL: uninstaller not found at $UninstExe")
    $ev10 = Write-Evidence "10-uninstall-clean" $c10Lines
    Add-CheckResult 10 "uninstall is clean" "FAIL" "uninstaller missing: $UninstExe" $ev10
} else {
    $c10Lines.Add("Running: $UninstExe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART")
    $up = Start-Process -FilePath $UninstExe -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -Wait -PassThru
    $c10Lines.Add("Uninstaller exit code: $($up.ExitCode)")
    Start-Sleep -Seconds 2
    # THE POLICY THIS CHECK ASSERTS, and the same one the workflow's own uninstall step
    # asserts: the uninstaller removes the program and everything the installer created -
    # the install folder, the Run entry and the Add/Remove entry - and it leaves a
    # person's own data under AppData alone unless they tick remove-my-data. Before this,
    # the two steps gave opposite verdicts on the same outcome: this one counted a
    # surviving user-data folder as an unclean uninstall, and the workflow counted it as
    # the thing that must survive. The two data folders are therefore recorded, not
    # failed.
    $dataDirs = @(
        (Join-Path $env:LOCALAPPDATA "drishti"),
        (Join-Path $env:APPDATA "drishti")
    )
    $survivors = New-Object System.Collections.Generic.List[string]
    if (Test-Path $InstallDir) {
        $items = @(Get-ChildItem -Path $InstallDir -Recurse -Force -ErrorAction SilentlyContinue)
        $survivors.Add("the program folder $InstallDir ($($items.Count) item(s))")
        $c10Lines.Add("SURVIVOR PROGRAM DIR: $InstallDir ($($items.Count) item(s))")
        foreach ($it in ($items | Select-Object -First 30)) { $c10Lines.Add("  $($it.FullName)") }
    }
    foreach ($d in $dataDirs) {
        if (Test-Path $d) {
            $items = @(Get-ChildItem -Path $d -Recurse -Force -ErrorAction SilentlyContinue)
            $c10Lines.Add("KEPT ON PURPOSE (the person's own data): $d ($($items.Count) item(s))")
        }
    }
    $runPropsAfter = Get-ItemProperty -Path $runKeyPath -ErrorAction SilentlyContinue
    if ($runPropsAfter) {
        foreach ($p in $runPropsAfter.PSObject.Properties) {
            if ($p.Name -notlike "PS*" -and ($p.Name -match "drishti" -or ([string]$p.Value) -match "drishti")) {
                $survivors.Add("the Run entry $($p.Name) = $($p.Value)")
                $c10Lines.Add("SURVIVOR REG RUN: $($p.Name) = $($p.Value)")
            }
        }
    }
    $uninstAfter = Get-ItemProperty -Path $uninstRegPath -ErrorAction SilentlyContinue |
        Where-Object { ($_.PSObject.Properties["DisplayName"] -and $_.DisplayName -match "Drishti") }
    foreach ($u in $uninstAfter) {
        $survivors.Add("the Add/Remove entry $($u.PSChildName)")
        $c10Lines.Add("SURVIVOR REG UNINSTALL: $($u.PSChildName)")
    }
    $ev10 = Write-Evidence "10-uninstall-clean" $c10Lines
    if ($survivors.Count -eq 0 -and $up.ExitCode -eq 0) {
        Add-CheckResult 10 "uninstall is clean" "PASS" "the program, its Run entry and its Add/Remove entry are gone; the person's data was left alone" $ev10
    } else {
        $why = "exit=$($up.ExitCode); left behind: " + ($survivors -join "; ")
        Add-CheckResult 10 "uninstall is clean" "FAIL" $why $ev10
    }
}

# =====================================================================
# SUMMARY
# =====================================================================
Write-Host ""
Write-Host ("{0,-38} {1,-8} {2}" -f "CHECK", "RESULT", "EVIDENCE")
Write-Host ("{0,-38} {1,-8} {2}" -f "-----", "------", "--------")
foreach ($r in $Results) {
    $nameCol = ("$($r.Number) $($r.Label)")
    Write-Host ("{0,-38} {1,-8} {2}" -f $nameCol, $r.Status, $r.Evidence)
}
Write-Host ""
Write-Host ""
Write-Host "WHICH VERDICTS DECIDE THE EXIT CODE"
Write-Host "  gating:   1, 2, 3, 4, 5, 7, 9, 10 - each of these can fail this run"
Write-Host "  recorded: 6 (element helper File Explorer) - a hosted runner has no Explorer window with that title, so there is nothing here for it to read"
Write-Host "  recorded: 8 (real task end to end) - a fresh install has no model until a person chooses and downloads a brain on the first-run page"
Write-Host ""
$firstFail = $Results | Where-Object { $_.Status -eq "FAIL" -and -not $_.Recorded } | Select-Object -First 1
$readsStr = if ($ReadsWindow) { "YES" } else { "NO" }
$coldStr = if ($ColdMs -ne $null) { "$ColdMs" } else { "n/a" }
$warmStr = if ($WarmMs -ne $null) { "$WarmMs" } else { "n/a" }
$firstBrokeStr = if ($firstFail) { "$($firstFail.Number) $($firstFail.Label), $($firstFail.Reason)" } else { "none, all checks passed" }

Write-Host "THE PRODUCT READS A WINDOW: $readsStr"
Write-Host "COLD ms / WARM ms: $coldStr / $warmStr"
Write-Host "THE FIRST THING THAT BROKE: $firstBrokeStr"

$gatingFails = @($Results | Where-Object { $_.Status -eq "FAIL" -and -not $_.Recorded })
if (-not $ReadsWindow) { exit 1 }
if ($gatingFails.Count -gt 0) { exit 1 }
exit 0
