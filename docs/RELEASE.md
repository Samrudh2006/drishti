# Cutting a release

What 0.1.9 was cut with, written down so the next one does not have to rediscover it. Every
line here is something that went wrong at least once.

## The checklist

1. **The gated lanes, on the head being released.** `client-exe`, `linux` 3.11, 3.12 and
   3.13, `macos`, `wheel`. Read the run's jobs, not the run's status: a `ci` run's length is
   queue plus its slowest job, so a 35-minute run is not evidence that anything timed out.
2. **The Windows proof: `windows-installer` on the tag.** It builds the installer and then
   proves it on the runner - silent install, the files are there, the Add/Remove entry
   exists, the installed exe starts, silent uninstall removes the folder, and a planted
   user-data file survives. **No Release is published until this job is green.**
3. **`windows-engine` and `windows-session`, recorded by name.** These two prove the engine
   actually drives a desktop. They run on `main` and on tags only, so on a release they are
   looked at deliberately rather than hoped about. If either is red, the release notes say
   so in plain words, with what the evidence for the same claim is instead - for 0.1.9 that
   was `client-exe` green on every head, with the run ids named. A lane that turns "always
   red" into "never looked at" is worse than the red.
4. **The asset, from the downloaded file.** Download the published asset and take its size
   and sha256 from that, never from the build log, and check the `.sha256` asset agrees.
   **Then write that digest into `packaging/installer.sha256`**, which is a claim about one
   specific published file: the next person to rebuild the installer will find it disagrees,
   and a tree that records v0.1.4's digest while the README offers 0.1.9's is a claim nobody
   can check. Update it from the download, in the same pass that updates the README.
5. **The package manifests.** Scoop's `drishti.json` takes the version, the release URL and
   the hash. Winget's manifests go into the fork with no pull request unless someone is
   awake to answer it. Both need a token that can write those two repositories, which the
   release token cannot - ask for one rather than half-doing it.
6. **The notes say what the build does not prove.** Every release so far has had something:
   an unverified provider, an absent measurement, a known abort. Naming it is what makes
   the rest of the page worth reading.

## What a release is not

It is not a green `ci`. `ci` on `main` has been red for long stretches - 0.1.9 shipped from a
head where five of eight jobs were red - because three of them (`windows`, `windows-312`,
`windows-313`) have been red for far longer than any single night, and gating a release on a
lane nobody has made green yet would mean never releasing. The gates are the lanes in item
1, the Windows proof in item 2, and the two lanes in item 3 recorded honestly.

The `0x80000003` abort is not a 3.12 bug. On 19 December 2026 the same signature appeared on
3.11.9 in the `windows` job (run `50437760440`, branch `probe-page-content`, two minutes in),
so the CPython 3.12 explanation written into `client/setup.py` covers one sighting and not
the class. `windows-312` still tracks it; it is not a gate.
