# Signing the installer

Unsigned builds get a SmartScreen warning and a "Windows protected your PC"
dialog, which is exactly the friction that makes a personal tool feel unsafe.

## SignPath (free for open source)

1. Apply at <https://signpath.org/> with the repository URL, the licence (MIT,
   throughout this repository; Apache-2.0 covers two ideas taken without code, not
   any file here) and the build workflow.
2. Once approved, add the project slug and policy slug as repository variables
   (`SIGNPATH_ORGANIZATION_ID`, `SIGNPATH_PROJECT_SLUG`, `SIGNPATH_POLICY_SLUG`)
   and `SIGNPATH_API_TOKEN` as a secret.
3. The release workflow submits the unsigned installer, waits for the signed
   artifact and publishes that instead.

## What gets signed

- `drishti-<version>-setup.exe` - the installer built from the PyInstaller folder
- the upstream client's MSI, if the installer still fetches one - **not ours to
  sign**; it ships signed by whoever publishes it. Verify it against the published
  SHA-256 (install.bat does) and do not re-sign it.

## Until signing is in place

`install.bat` prints the SHA-256 it verified, so a user can check the download
by hand. The README says the build is unsigned; it does not pretend otherwise.
