"""The two one-line installers: what they promise, checked where it can be checked.

A one-line install that pipes a script into a shell is a trust ask, and two things make
it one a careful person can accept: the script can be read before it runs, and a download
is refused unless it matches the digest published beside it. The first is a fact about
where the file lives. The second is behaviour, and for the shell script it is proved here
by putting a `curl` of our own first on PATH: it answers from fixtures, so a matching
digest, a digest that does not match, and a release that publishes no digest at all are
three runs of the real script rather than three readings of it.

What this file cannot prove: the PowerShell script has never run on Windows from here.
There is no PowerShell on this machine and no registry to read, so what is checked is that
it parses where PowerShell exists (the CI runners have it) and that the order it is built
around - hash first, run second - is the order in the file. Its first real run is a
Windows runner's, and nothing here should be read as standing in for that.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SH = ROOT / "scripts" / "install" / "install.sh"
PS1 = ROOT / "scripts" / "install" / "install.ps1"

# The shell half runs only where there is a shell to run it with; the Windows runners
# have no `sh` on PATH, and a skip there is honest rather than a pass.
HAS_SH = shutil.which("sh") is not None
shell_only = pytest.mark.skipif(not HAS_SH, reason="no sh on this machine")
# The shell script is the Linux installer: off Linux it refuses in one sentence before it reads
# the release, so the download, the digest and the already-installed paths below cannot be
# reached from a macOS or Windows runner. They are skipped there for that reason, and the
# refusal itself is asserted on every host by test_it_refuses_a_platform_it_is_not_for.
linux_installer_only = pytest.mark.skipif(
    sys.platform != "linux",
    reason=(
        "install.sh is the Linux installer, and off Linux it refuses before it reads the release, so "
        "the download, digest and already-installed paths cannot be reached on this host. The refusal "
        "itself is asserted here by test_it_refuses_a_platform_it_is_not_for"
    ),
)

ASSET = "drishti-0.1.9-linux-x86_64.tar.gz"
BASE = "https://github.com/Samrudh2006/drishti/releases/download/v0.1.9"

# A stand-in for curl: it answers from the fixtures the test sets in the environment and
# writes the URL it was asked for, so a run that downloads nothing can be told apart from
# a run that downloads something and refuses it.
CURL_SHIM = """#!/bin/sh
out=""
url=""
while [ $# -gt 0 ]; do
  case $1 in
    -o) out=$2; shift 2 ;;
    -*) shift ;;
    *) url=$1; shift ;;
  esac
done
printf '%s\\n' "$url" >> "$FAKE_LOG"
if [ -n "$out" ]; then
  case $url in
    *.tar.gz.sha256) printf '%s\\n' "$FAKE_DIGEST" > "$out" ;;
    *.tar.gz) cp "$FAKE_TARBALL" "$out" ;;
    *) exit 22 ;;
  esac
else
  case $url in
    *api.github.com*) printf '%s' "$FAKE_RELEASE_JSON" ;;
    *) exit 22 ;;
  esac
fi
"""

RELEASE = """{
  "tag_name": "v0.1.9",
  "assets": [
    {"name": "%(asset)s", "browser_download_url": "%(base)s/%(asset)s"},
    {"name": "%(asset)s.sha256", "browser_download_url": "%(base)s/%(asset)s.sha256"}
  ]
}
""" % {"asset": ASSET, "base": BASE}

RELEASE_WITHOUT_DIGEST = """{
  "tag_name": "v0.1.9",
  "assets": [
    {"name": "%(asset)s", "browser_download_url": "%(base)s/%(asset)s"}
  ]
}
""" % {"asset": ASSET, "base": BASE}


class Harness:
    """A throwaway home, a fake curl, and a tarball that carries an installer of ours."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        curl = self.bin / "curl"
        curl.write_text(CURL_SHIM, encoding="utf-8")
        curl.chmod(0o755)

        self.home = tmp_path / "home"
        (self.home / ".local" / "bin").mkdir(parents=True)

        package = tmp_path / "pkg"
        package.mkdir()
        inner = package / "install.sh"
        inner.write_text(
            '#!/bin/sh\nprintf "the installer in the tarball ran\\n" > "$FAKE_MARKER"\n',
            encoding="utf-8",
        )
        inner.chmod(0o755)
        self.tarball = tmp_path / ASSET
        subprocess.run(["tar", "-czf", str(self.tarball), "-C", str(tmp_path), "pkg"], check=True)
        self.digest = hashlib.sha256(self.tarball.read_bytes()).hexdigest()
        self.log = tmp_path / "curl.log"
        self.marker = tmp_path / "ran"

    def launcher(self, says: str) -> None:
        """What `drishti --version` answers from the installed launcher."""
        launcher = self.home / ".local" / "bin" / "drishti"
        launcher.write_text(f'#!/bin/sh\necho "{says}"\n', encoding="utf-8")
        launcher.chmod(0o755)

    def run(
        self, *, digest: str | None, release: str = RELEASE, uname: str | None = None
    ) -> "subprocess.CompletedProcess[str]":
        path = str(self.bin)
        if uname is not None:
            fake = self.root / "fakebin"
            fake.mkdir(exist_ok=True)
            (fake / "uname").write_text(f"#!/bin/sh\necho {uname}\n", encoding="utf-8")
            (fake / "uname").chmod(0o755)
            path = f"{fake}:{path}"
        self.log.write_text("", encoding="utf-8")
        env = {
            **os.environ,
            "PATH": f"{path}:{os.environ.get('PATH', '')}",
            "HOME": str(self.home),
            "XDG_DATA_HOME": str(self.home / "share"),
            "TMPDIR": str(self.root / "tmp"),
            "FAKE_LOG": str(self.log),
            "FAKE_RELEASE_JSON": release,
            "FAKE_DIGEST": digest if digest is not None else self.digest,
            "FAKE_TARBALL": str(self.tarball),
            "FAKE_MARKER": str(self.marker),
        }
        (self.root / "tmp").mkdir(exist_ok=True)
        return subprocess.run(["sh", str(SH)], capture_output=True, text=True, env=env, timeout=120)

    def downloads(self) -> list[str]:
        return [line for line in self.log.read_text(encoding="utf-8").splitlines() if line]


@shell_only
@pytest.mark.skipif(
    sys.platform == "win32",
    reason="the `bash` on PATH on the Windows runner is WSL's stub, which answers in UTF-16 "
    "that no distribution is installed ('wsl.exe --install <Distro>') - it is not a shell "
    "that can parse anything. The script is parsed on Linux and macOS, which is where the "
    "shell installer runs.",
)
def test_the_shell_script_parses() -> None:
    for shell in ("sh", "bash"):
        if shutil.which(shell) is None:
            continue
        # A forward-slash path: on the Windows runner the shell is MINGW's, and it reads
        # the backslashes in D:\\a\\drishti\\... as escapes, so it was handed a filename that
        # does not exist and answered 1 with nothing to read (run 50873491299).
        result = subprocess.run([shell, "-n", SH.as_posix()], capture_output=True, text=True)
        assert result.returncode == 0, f"{shell} -n {SH.as_posix()} said: {result.stderr}"


@shell_only
@linux_installer_only
def test_a_tarball_that_does_not_match_the_published_digest_is_refused(tmp_path: Path) -> None:
    """The whole point of the digest is that this run installs nothing and runs nothing."""
    harness = Harness(tmp_path)
    result = harness.run(digest="0" * 64)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "does not match the published SHA-256" in result.stdout
    assert "nothing was installed and nothing was run" in result.stdout
    assert not harness.marker.exists(), "the installer in the tarball ran on a download that did not match"


@shell_only
@linux_installer_only
def test_a_tarball_that_matches_reaches_the_installer_it_carries(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    result = harness.run(digest=harness.digest)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "The download matches the published SHA-256." in result.stdout
    assert harness.marker.exists(), "the installer in the tarball never ran on a download that matched"


@shell_only
@linux_installer_only
def test_a_release_with_no_linux_tarball_is_refused(tmp_path: Path) -> None:
    """Today's real state: the newest release carries the Windows installer only."""
    harness = Harness(tmp_path)
    windows_only = """{
  "tag_name": "v0.1.9",
  "assets": [
    {"name": "Drishti-0.1.9-setup.exe", "browser_download_url": "%(base)s/Drishti-0.1.9-setup.exe"}
  ]
}
""" % {"base": BASE}
    result = harness.run(digest=None, release=windows_only)
    assert result.returncode != 0
    assert "publishes no Linux tarball" in result.stdout
    assert "nothing was downloaded" in result.stdout
    assert harness.downloads() == ["https://api.github.com/repos/Samrudh2006/drishti/releases/latest"]


@shell_only
@linux_installer_only
def test_a_release_with_no_published_digest_is_refused(tmp_path: Path) -> None:
    """A missing .sha256 is not a reason to skip the check; it is a reason to stop."""
    harness = Harness(tmp_path)
    result = harness.run(digest=None, release=RELEASE_WITHOUT_DIGEST)
    assert result.returncode != 0
    assert "nothing to check a download against" in result.stdout
    assert not harness.marker.exists()
    assert len(harness.downloads()) == 1, "it downloaded more than the release listing it had to read"


@shell_only
@pytest.mark.skipif(
    sys.platform == "win32",
    reason="this test hands the script a fake `uname` on PATH; on the Windows runner the "
    "shell is MINGW's and the real uname answers first, so the script is told MINGW64 "
    "instead of Darwin and refuses with the right sentence for the wrong reason. The "
    "refusal itself is covered on Linux and macOS, which is where the shell installer runs.",
)
def test_it_refuses_a_platform_it_is_not_for(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    result = harness.run(digest=None, uname="Darwin")
    assert result.returncode != 0
    assert "this is macOS" in result.stdout
    assert "nothing was downloaded" in result.stdout
    assert harness.downloads() == [], "it reached the network on a platform it does not serve"


@shell_only
@linux_installer_only
def test_it_says_there_is_nothing_to_do_when_the_newest_release_is_installed(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.launcher("drishti 0.1.9")
    result = harness.run(digest=None)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "already installed" in result.stdout
    assert "nothing was downloaded" in result.stdout
    assert not harness.marker.exists()
    assert len(harness.downloads()) == 1, "it downloaded more than the release listing"


def test_neither_script_pins_a_tag() -> None:
    """A tag written into an installer is a tag that goes stale the moment a release is cut."""
    for path in (SH, PS1):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"v0\.\d+\.\d+", text), f"{path.name} names a release tag"


def test_the_windows_script_hashes_the_download_before_it_runs_anything() -> None:
    text = PS1.read_text(encoding="utf-8")
    assert "Get-FileHash" in text
    assert "does not match the published SHA-256" in text
    assert "$_.name -eq ($asset.name + '.sha256')" in text, "the digest is not looked for beside the asset it describes"
    hash_at = text.index("Get-FileHash")
    run_at = text.index("Start-Process")
    assert hash_at < run_at, "the installer is started before the download is hashed"
    assert "iex" not in text.split("Get-FileHash")[1], "a downloaded file is piped into a shell"


@pytest.mark.skipif(
    shutil.which("pwsh") is None and shutil.which("powershell") is None,
    reason="no PowerShell here; the CI runners have it, and the parse check runs there",
)
def test_the_windows_script_parses() -> None:
    shell = shutil.which("pwsh") or shutil.which("powershell")
    assert shell is not None
    source = str(PS1).replace("'", "''")
    result = subprocess.run(
        [shell, "-NoProfile", "-Command", f"$null = [scriptblock]::Create((Get-Content -Raw '{source}'))"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
