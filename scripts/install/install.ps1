# Drishti for Windows: the whole install, in one line.
#
#   irm https://raw.githubusercontent.com/Samrudh2006/drishti/main/scripts/install/install.ps1 | iex
#
# Read it before you run it. The line above fetches this file from the branch named in
# its path, so this is the file, and the same file is readable here:
#   https://github.com/Samrudh2006/drishti/blob/main/scripts/install/install.ps1
#
# What it does, in this order, and nothing else:
#   1. says whether Drishti is already installed, and which version
#   2. asks GitHub for the newest release and reads its asset list
#   3. downloads the installer and the .sha256 published beside it
#   4. hashes the download and stops unless it equals that published digest
#   5. runs the installer silently for this account and says where it put things
#
# It needs no administrator and no winget. It writes nothing outside what the installer
# writes: %LOCALAPPDATA%\Programs\Drishti, the Start menu, and settings under
# %APPDATA%\drishti on first run. A failure is one sentence a person can act on.

$ErrorActionPreference = 'Stop'
# Windows PowerShell 5.1's progress bar makes a 90 MB download crawl, and it is not
# information a person needs.
$ProgressPreference = 'SilentlyContinue'

$Api = 'https://api.github.com/repos/Samrudh2006/drishti/releases/latest'
$Releases = 'https://github.com/Samrudh2006/drishti/releases'
# The stable id from packaging/drishti-installer.iss. Inno Setup keys its Add or remove
# programs entry on it, so this is where an installed Drishti says what version it is.
$UninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F1B2C9E-3A4D-4C57-9B2E-8D1A5C3F7E42}_is1'

# Piped into iex there is no script path; run as a file there is one. The difference is
# only how a failure ends: `exit` in a piped script closes the person's window.
$ScriptPath = $MyInvocation.MyCommand.Path
$Temp = $null

function Say([string] $Line) { Write-Host $Line }

function Finish([int] $Code, [string] $Line) {
  if ($Line) { Say $Line }
  if ($Temp -and (Test-Path $Temp)) {
    Remove-Item -Path $Temp -Recurse -Force -ErrorAction SilentlyContinue
  }
  if ($ScriptPath) { exit $Code }
}

function Get-InstalledVersion {
  $entry = Get-ItemProperty -Path $UninstallKey -ErrorAction SilentlyContinue
  if ($null -eq $entry) { return $null }
  return [string] $entry.DisplayVersion
}

function Get-LatestRelease {
  if ($PSVersionTable.PSVersion.Major -lt 6) {
    # 5.1 on an older Windows does not offer TLS 1.2 by default, and the failure reads
    # as "no network" when the network is fine.
    $protocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    [Net.ServicePointManager]::SecurityProtocol = $protocol
  }
  Invoke-RestMethod -Uri $Api -Headers @{ 'User-Agent' = 'drishti-install' }
}

if ($env:OS -ne 'Windows_NT') {
  Finish 1 'This is the Windows install script and this is not Windows, so nothing was downloaded. The script for Linux and macOS is https://github.com/Samrudh2006/drishti/blob/main/scripts/install/install.sh'
  return
}

if (-not [Environment]::Is64BitOperatingSystem) {
  Finish 1 'Drishti is a 64-bit program and this Windows is 32-bit, so nothing was downloaded: there is no 32-bit build.'
  return
}

$current = Get-InstalledVersion
if ($current) { Say "Drishti $current is already installed for this account." }

try {
  $release = Get-LatestRelease
} catch {
  Finish 1 'Could not reach github.com, so nothing was downloaded and nothing changed. Check the connection and run the same line again.'
  return
}

$version = ([string] $release.tag_name).TrimStart('v')
$asset = $release.assets | Where-Object { $_.name -like '*-setup.exe' } | Select-Object -First 1
if (-not $asset) {
  Finish 1 "The newest release ($version) publishes no Windows installer, so nothing was downloaded. Get it by hand from $Releases"
  return
}

$digestAsset = $release.assets | Where-Object { $_.name -eq ($asset.name + '.sha256') } | Select-Object -First 1
if (-not $digestAsset) {
  Finish 1 "Release $version publishes no .sha256 beside $($asset.name), so there is nothing to check a download against and nothing was installed. Get it by hand from $Releases"
  return
}

if ($current -eq $version) {
  Finish 0 "Drishti $version is already installed, so nothing was downloaded."
  return
}
if ($current) { Say "Upgrading Drishti $current to $version." } else { Say "Installing Drishti $version." }

if (Get-Process -Name 'drishti-client' -ErrorAction SilentlyContinue) {
  Finish 1 'Drishti is running, and its installer will not replace a running copy, so nothing was installed. Close Drishti and run the same line again.'
  return
}

$Temp = Join-Path ([IO.Path]::GetTempPath()) ('drishti-install-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $Temp -Force | Out-Null
$installer = Join-Path $Temp $asset.name
$digestFile = Join-Path $Temp ($asset.name + '.sha256')

try {
  Say "Downloading $($asset.name) ($([math]::Round($asset.size / 1MB)) MB) ..."
  Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $installer
  Invoke-WebRequest -Uri $digestAsset.browser_download_url -OutFile $digestFile
} catch {
  Finish 1 'The download failed, so nothing was installed. Check the connection and run the same line again.'
  return
}

$published = ((Get-Content -Path $digestFile -TotalCount 1) -split '\s+')[0].Trim().ToLowerInvariant()
if ($published -notmatch '^[0-9a-f]{64}$') {
  Finish 1 "The published .sha256 is not a SHA-256 digest, so nothing was installed. Get the installer by hand from $Releases"
  return
}

$actual = (Get-FileHash -Path $installer -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -ne $published) {
  Finish 1 "The download does not match the published SHA-256, so nothing was installed and nothing was run.`n  published:  $published`n  downloaded: $actual"
  return
}
Say 'The download matches the published SHA-256.'

# Invoke-WebRequest does not mark a file as downloaded from the internet, so this run
# does not meet SmartScreen; a person who runs the same file by hand after a browser
# download does, which is why the README says the warning may appear.
try {
  $process = Start-Process -FilePath $installer -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
} catch {
  Finish 1 "The installer did not start, so nothing was installed. Run it by hand from $Releases"
  return
}

if ($process.ExitCode -ne 0) {
  $kept = $installer
  $Temp = $null
  Finish 1 "The installer exited $($process.ExitCode), so Drishti may not be installed. The file it ran is still at $kept if you want to run it yourself."
  return
}

$installed = Get-InstalledVersion
$where = Join-Path $env:LOCALAPPDATA 'Programs\Drishti'
if (-not $installed) {
  Finish 1 "The installer finished but Add or remove programs has no Drishti entry, so it is not installed. Get the installer by hand from $Releases"
  return
}

Finish 0 "Drishti $installed is installed for this account in $where. Start it from the Start menu; settings and task history live in $env:APPDATA\drishti, and Settings > Apps uninstalls it."
