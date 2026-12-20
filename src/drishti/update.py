"""Updates: find a newer release, and prove it before anything is installed.

Nothing here runs on its own. `drishti update check|download` (or the app) calls it
only after the person asked, or on the daily check they opted into.

A check sends one GET to the releases API with two headers, `Accept` and a
`User-Agent`, and no cookies, no auth, no body and no machine or user id. A download
adds three GETs, for the signed manifest, its signature and the installer, all from
the same public release.

What makes an update trusted:

1. The release's manifest is signed with Ed25519 by a key that is not kept in the
   repository the release comes from, and it has to verify against a public key
   shipped in this build. A hijacked release account on its own cannot ship an
   update, and a build with no key verifies nothing at all.
2. The manifest's version is strictly newer than the running one, so an update is
   never a downgrade, and its tag is the tag of the release it came from.
3. The installer's size is a hard cap while it streams, and its SHA-256 has to match
   the manifest before the file is kept.
4. Every request, and every redirect, stays on HTTPS to a GitHub host.

The behaviour is pinned in `tests/test_update_characterization.py`, message by
message, because every refusal here is a sentence a person reads.

Known defects, ported as they were and pinned by those tests rather than quietly
changed. Each one is a decision for its own commit:

TODO: the "older than the running version" refusal is unreachable, so rule 2 above
      holds only through the manifest check, not through that message.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import http.client
import ipaddress
import json
import os
import re
import ssl
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlsplit

# Drishti has no release repository of its own yet, so there is nothing to check
# against and nothing to install. Until a Drishti feed exists, with Drishti's own
# signing key behind it, the checker is inert: `check` answers no_feed and
# `download` refuses, and neither touches the network. The feed, the user agent,
# the manifest and the signature carry Drishti's names, so that a feed that does
# exist one day cannot be mistaken for another project's.
FEED_REPO = ""
USER_AGENT = "Drishti-update-check"
TIMEOUT = 10.0  # seconds, per connect and per read
MANIFEST_NAME = "drishti-update.json"
SIGNATURE_NAME = MANIFEST_NAME + ".sig"
# The record of the last two downloads, kept in the app's own folder rather than
# in the folder the person chose for downloads: two installers there should look
# like two installers, not two installers and a file they did not ask for.
RECORD_NAME = "update-record.json"
# The fake feed the end-to-end tests serve on 127.0.0.1. Not a real repository.
TEST_FEED_REPO = "drishti/test-feed"
MAX_API_BYTES = 4 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_SIGNATURE_BYTES = 4 * 1024
MAX_ASSET_BYTES = 2 * 1024 * 1024 * 1024  # a manifest asking for more is refused
MAX_REDIRECTS = 5
GITHUB_HOSTS = frozenset(
    {"github.com", "api.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
)
PLATFORMS = ("macos-arm64", "windows-x64", "linux-x86_64")
KEYS_FILE = Path(__file__).with_name("update_keys.json")

# For the end-to-end tests only: a fake GitHub on this machine. Honoured only for a
# loopback address, and only then is a test key file read; the real feed always uses
# the keys shipped in this build.
TEST_FEED_ENV = "DRISHTI_UPDATE_TEST_FEED"
TEST_KEYS_ENV = "DRISHTI_UPDATE_TEST_KEYS"

SEMVER = re.compile(r"(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})")
TAG = re.compile(r"v" + SEMVER.pattern)
ASSET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
TOP_KEYS = {"schema", "version", "tag", "published", "notes_url", "assets"}
ASSET_KEYS = {
    "macos-arm64": {"name", "sha256", "size", "team_id"},
    "windows-x64": {"name", "sha256", "size", "publisher"},
    "linux-x86_64": {"name", "sha256", "size"},
}

Version = tuple[int, int, int]


class UpdateError(Exception):
    """A refusal or a failure, in words a person can read."""


# -- where releases live ----------------------------------------------------


@dataclass(frozen=True)
class Feed:
    """Where releases are listed and downloaded, and which hosts may answer."""

    repo: str = FEED_REPO
    api_base: str = "https://api.github.com"
    download_base: str = "https://github.com"
    allowed: frozenset[str] = GITHUB_HOSTS
    scheme: str = "https"
    keys_file: Path | None = None  # None: the keys shipped in this build

    @property
    def releases_api(self) -> str:
        return f"{self.api_base}/repos/{self.repo}/releases?per_page=20"

    @property
    def configured(self) -> bool:
        """Whether there is a feed at all. A build with no feed checks nothing."""
        return bool(self.repo)

    @property
    def releases_page(self) -> str:
        return f"{self.download_base}/{self.repo}/releases" if self.repo else ""

    def asset_url(self, tag: str, name: str) -> str:
        return f"{self.download_base}/{self.repo}/releases/download/{tag}/{name}"

    def check_url(self, url: str) -> None:
        """Refuse anything that is not this feed's scheme, host and port."""
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        netloc = host if parts.port is None else f"{host}:{parts.port}"
        if parts.scheme != self.scheme or netloc not in self.allowed or parts.username or parts.password:
            raise UpdateError(
                f"Refused a download from {parts.scheme}://{netloc or '?'}: updates come only from GitHub over HTTPS."
            )

    @classmethod
    def loopback(cls, base: str, keys_file: Path | None = None, repo: str = TEST_FEED_REPO) -> Feed:
        """The fake GitHub the end-to-end tests run against. Any other address is refused."""
        parts = urlsplit(base.rstrip("/"))
        host = (parts.hostname or "").lower()
        try:
            loop = host == "localhost" or ipaddress.ip_address(host).is_loopback
        except ValueError:
            loop = False
        if parts.scheme != "http" or not loop or parts.port is None:
            raise UpdateError(f"{TEST_FEED_ENV} must be http://127.0.0.1:PORT, got {base!r}")
        netloc = f"{host}:{parts.port}"
        root = f"http://{netloc}"
        return cls(
            repo=repo,
            api_base=root + "/api",
            download_base=root,
            allowed=frozenset({netloc}),
            scheme="http",
            keys_file=keys_file,
        )


def default_feed(environ: dict[str, str] | None = None) -> Feed:
    """The real feed, or the local test one when the environment names it."""
    env = os.environ if environ is None else environ
    test = env.get(TEST_FEED_ENV)
    if not test:
        return Feed()
    keys = env.get(TEST_KEYS_ENV)
    print(f"note: update feed is the local test feed {test}", file=sys.stderr)
    return Feed.loopback(test, keys_file=Path(keys) if keys else None)


# -- the wire ---------------------------------------------------------------


def _tls_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:  # pragma: no cover - certifi is a pinned dependency
        return ssl.create_default_context()


def _open(feed: Feed, url: str, accept: str, timeout: float) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
    """GET `url`, following redirects only to allowed hosts. Returns (connection, response)."""
    for _ in range(MAX_REDIRECTS + 1):
        feed.check_url(url)
        parts = urlsplit(url)
        host = parts.hostname or ""
        conn: http.client.HTTPConnection
        if parts.scheme == "https":
            conn = http.client.HTTPSConnection(host, parts.port, timeout=timeout, context=_tls_context())
        else:
            conn = http.client.HTTPConnection(host, parts.port, timeout=timeout)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        try:
            # Exactly two headers of our own: no cookies, no auth, no body.
            conn.putrequest("GET", path, skip_accept_encoding=True)
            conn.putheader("Accept", accept)
            conn.putheader("User-Agent", USER_AGENT)
            conn.endheaders()
            resp = conn.getresponse()
        except (OSError, http.client.HTTPException) as exc:
            conn.close()
            raise UpdateError(_network_words(exc, timeout)) from None
        if resp.status in (301, 302, 303, 307, 308):
            location = resp.getheader("Location")
            conn.close()
            if not location:
                raise UpdateError("GitHub sent a redirect without a destination.")
            url = urljoin(url, location)
            continue
        if resp.status != 200:
            conn.close()
            raise UpdateError(_status_words(resp.status))
        return conn, resp
    raise UpdateError("Too many redirects from GitHub.")


def _status_words(status: int) -> str:
    if status == 404:
        return "The release or one of its files was not found on GitHub."
    if status in (403, 429):
        return "GitHub is limiting requests right now. Try again in an hour."
    return f"GitHub answered {status}. Try again later."


def _network_words(exc: BaseException, timeout: float) -> str:
    if isinstance(exc, TimeoutError) or "timed out" in str(exc):
        return f"GitHub did not answer within {timeout:g} seconds. Check your connection and try again."
    if isinstance(exc, ssl.SSLError):
        return "The secure connection to GitHub failed, so nothing was downloaded."
    return "Could not reach GitHub. Check your connection and try again."


def fetch(feed: Feed, url: str, cap: int, accept: str = "application/octet-stream", timeout: float = TIMEOUT) -> bytes:
    """One body, read with a cap. More than `cap` bytes is a refusal, not a truncation."""
    conn, resp = _open(feed, url, accept, timeout)
    try:
        out = bytearray()
        while True:
            try:
                chunk = resp.read(65536)
            except (OSError, http.client.HTTPException) as exc:
                raise UpdateError(_network_words(exc, timeout)) from None
            if not chunk:
                return bytes(out)
            out += chunk
            if len(out) > cap:
                raise UpdateError("A file from GitHub was larger than allowed, so it was refused.")
    finally:
        conn.close()


# -- versions ---------------------------------------------------------------


def parse_version(text: str) -> Version:
    """`1.2.3` as numbers. Anything else is refused, with the text that was given."""
    match = SEMVER.fullmatch(text.strip())
    if not match:
        raise UpdateError(f"{text!r} is not a version like 1.2.3.")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def tag_version(tag: str | None) -> Version | None:
    """`v1.2.3` as numbers, or None for a tag that is not one."""
    match = TAG.fullmatch(tag or "")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3))) if match else None


def platform_id(system: str | None = None, machine: str | None = None) -> str:
    """The name a release uses for this build, or an UpdateError when it has none.

    It used to answer `system-machine` for anything it did not recognise, which matched no
    release asset and came back as `no_build` - "Drishti 1.3.0 has no build for this
    computer (plan9-mips)". That sentence is true and it is the wrong one: a platform this
    project has never built for is not a missing asset in a release, it is a computer the
    updates do not serve, and the person reading it is being told to look for a file that
    will never be there. Refused here, in the same words the rest of the update path uses.
    """
    import platform

    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    if system == "darwin" and machine in ("arm64", "aarch64"):
        return "macos-arm64"
    if system == "windows" and machine in ("amd64", "x86_64"):
        return "windows-x64"
    if system == "linux" and machine in ("x86_64", "amd64"):
        return "linux-x86_64"
    raise UpdateError(f"This computer ({system}/{machine}) is not a supported platform for Drishti updates.")


# -- the keys a build trusts ------------------------------------------------


def load_keys(path: Path | None = None) -> list[bytes]:
    """The raw 32-byte Ed25519 public keys this build ships.

    Format: {"schema": 1, "keys": [{"id": "2026-12", "ed25519": "<base64>"}]}. A
    missing file means no keys, which means nothing can be verified; a damaged one
    is a refusal rather than a silent empty list.
    """
    path = path or KEYS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        raise UpdateError("This build's update key file is damaged, so no update can be verified.") from None
    entries = data.get("keys") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise UpdateError("This build's update key file is damaged, so no update can be verified.")
    keys: list[bytes] = []
    for entry in entries:
        encoded = entry.get("ed25519") if isinstance(entry, dict) else None
        try:
            key = base64.b64decode(encoded or "", validate=True)
        except (binascii.Error, ValueError):
            key = b""
        if len(key) != 32:
            raise UpdateError("This build's update key file has a key that is not an Ed25519 public key.")
        keys.append(key)
    return keys


def verify_signature(manifest: bytes, signature_b64: bytes, keys: list[bytes]) -> None:
    """Raise unless one of `keys` signed `manifest`. Returns nothing, and trusts nothing else."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if not keys:
        raise UpdateError("This build has no update key, so no update can be verified.")
    try:
        signature = base64.b64decode(b"".join(signature_b64.split()), validate=True)
    except (binascii.Error, ValueError):
        raise UpdateError("The update's signature is not readable, so the update was refused.") from None
    if len(signature) != 64:
        raise UpdateError("The update's signature is not readable, so the update was refused.")
    for key in keys:
        try:
            Ed25519PublicKey.from_public_bytes(key).verify(signature, manifest)
            return
        except InvalidSignature:
            continue
    raise UpdateError("The update is not signed by Drishti's update key, so it was refused.")


# -- the manifest -----------------------------------------------------------


@dataclass
class Asset:
    """One platform's installer, as the signed manifest describes it."""

    platform: str
    name: str
    sha256: str
    size: int
    team_id: str | None = None
    publisher: str | None = None


@dataclass
class Manifest:
    version: str
    tag: str
    published: str
    notes_url: str
    assets: dict[str, Asset] = field(default_factory=dict)


def parse_manifest(raw: bytes) -> Manifest:
    """Schema 1 exactly, shared with the release workflow. Anything else is refused."""
    bad = "The update's manifest is not valid, so the update was refused"
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise UpdateError(f"{bad} (not JSON).") from None
    if not isinstance(data, dict) or set(data) != TOP_KEYS:
        raise UpdateError(f"{bad} (unexpected fields).")
    if data["schema"] != 1 or isinstance(data["schema"], bool):
        raise UpdateError(f"{bad} (schema {data['schema']!r}, this build reads 1).")
    version, tag = data["version"], data["tag"]
    if not isinstance(version, str) or not SEMVER.fullmatch(version) or tag != f"v{version}":
        raise UpdateError(f"{bad} (version {version!r}, tag {tag!r}).")
    for key in ("published", "notes_url"):
        if not isinstance(data[key], str):
            raise UpdateError(f"{bad} ({key}).")
    if not isinstance(data["assets"], dict):
        raise UpdateError(f"{bad} (assets).")
    assets: dict[str, Asset] = {}
    for platform, asset in data["assets"].items():
        if platform not in ASSET_KEYS or not isinstance(asset, dict) or set(asset) != ASSET_KEYS[platform]:
            raise UpdateError(f"{bad} (asset {platform!r}).")
        name, digest, size = asset["name"], asset["sha256"], asset["size"]
        if not isinstance(name, str) or not ASSET_NAME.fullmatch(name) or ".." in name:
            raise UpdateError(f"{bad} (asset name {name!r}).")
        if not isinstance(digest, str) or not SHA256_HEX.fullmatch(digest):
            raise UpdateError(f"{bad} (sha256 of {name}).")
        if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_ASSET_BYTES:
            raise UpdateError(f"{bad} (size of {name}).")
        extra = {key: asset[key] for key in ("team_id", "publisher") if key in asset}
        for key, value in extra.items():
            if value is not None and not (isinstance(value, str) and 0 < len(value) <= 200):
                raise UpdateError(f"{bad} ({key} of {name}).")
        if extra.get("team_id") is not None and not re.fullmatch(r"[A-Z0-9]{10}", extra["team_id"]):
            raise UpdateError(f"{bad} (team_id of {name}).")
        assets[platform] = Asset(platform, name, digest, size, **extra)
    return Manifest(version, tag, data["published"], data["notes_url"], assets)


# -- the check --------------------------------------------------------------


@dataclass
class Found:
    """A verified, newer release with a build for this platform."""

    manifest: Manifest
    asset: Asset
    release_url: str

    def as_json(self, current: str, feed: Feed) -> dict[str, Any]:
        manifest, asset = self.manifest, self.asset
        return {
            "status": "available",
            "current": current,
            "version": manifest.version,
            "tag": manifest.tag,
            "published": manifest.published,
            "notes_url": self.release_url,
            "releases_url": feed.releases_page,
            "platform": asset.platform,
            "asset": {
                "name": asset.name,
                "size": asset.size,
                "sha256": asset.sha256,
                "team_id": asset.team_id,
                "publisher": asset.publisher,
            },
        }


def pick_release(releases: object, current: Version) -> dict[str, Any] | None:
    """The newest published release, newer than `current`, carrying a manifest and its signature.

    Never a draft, never a prerelease, never a tag that is not vX.Y.Z, and never an
    older or equal version.
    """
    best: dict[str, Any] | None = None
    best_version = current
    for release in releases if isinstance(releases, list) else []:
        if not isinstance(release, dict) or release.get("draft") is not False or release.get("prerelease") is not False:
            continue
        tag_name = release.get("tag_name")
        version = tag_version(tag_name if isinstance(tag_name, str) else "")
        if version is None or version <= best_version:
            continue
        names = {asset.get("name") for asset in release.get("assets") or [] if isinstance(asset, dict)}
        if MANIFEST_NAME in names and SIGNATURE_NAME in names:
            best, best_version = release, version
    return best


def check(
    current_version: str, platform: str | None = None, feed: Feed | None = None, timeout: float = TIMEOUT
) -> dict[str, Any]:
    """Ask GitHub once whether a verified newer release exists.

    Answers a JSON-able dict whose `status` is available, up_to_date, no_key,
    no_build or no_feed. Raises UpdateError for anything refused or failed.

    A build with no feed answers no_feed before anything else happens: no request,
    no download, no key read. That is the shipped state until Drishti has a release
    repository and its own signing key.
    """
    feed = feed or default_feed()
    if not feed.configured:
        # `no_feed` is the answer on EVERY computer, including one this project does not
        # build for: the question it answers is "is there a feed at all", and it comes
        # before anything asks which platform this is. So the platform is named when it
        # can be and left empty when it cannot, rather than refusing a check whose answer
        # is already known.
        try:
            resolved = platform or platform_id()
        except UpdateError:
            resolved = ""
        return {
            "current": current_version,
            "platform": resolved,
            "releases_url": "",
            "status": "no_feed",
            "message": "This build has no update feed yet, so it does not check for or download updates.",
        }
    current = parse_version(current_version)
    platform = platform or platform_id()
    base: dict[str, Any] = {"current": current_version, "platform": platform, "releases_url": feed.releases_page}
    keys = load_keys(feed.keys_file)
    if not keys:
        # Nothing could be verified, so nothing is asked.
        return {
            **base,
            "status": "no_key",
            "message": "This build has no update key, so it cannot verify updates. Download new versions "
            "from the releases page.",
        }
    found = _find(feed, current, platform, keys, timeout)
    if isinstance(found, dict):
        return {**base, **found}
    return found.as_json(current_version, feed)


def _find(feed: Feed, current: Version, platform: str, keys: list[bytes], timeout: float) -> Found | dict[str, Any]:
    raw = fetch(feed, feed.releases_api, MAX_API_BYTES, accept="application/vnd.github+json", timeout=timeout)
    try:
        releases = json.loads(raw)
    except ValueError:
        raise UpdateError("GitHub's answer was not readable. Try again later.") from None
    release = pick_release(releases, current)
    if release is None:
        return {"status": "up_to_date", "message": "Drishti is up to date."}
    tag = release["tag_name"]
    manifest_raw = fetch(feed, feed.asset_url(tag, MANIFEST_NAME), MAX_MANIFEST_BYTES, timeout=timeout)
    signature = fetch(feed, feed.asset_url(tag, SIGNATURE_NAME), MAX_SIGNATURE_BYTES, timeout=timeout)
    verify_signature(manifest_raw, signature, keys)  # before anything in it is trusted
    manifest = parse_manifest(manifest_raw)
    if manifest.tag != tag:
        raise UpdateError(f"The signed manifest is for {manifest.tag}, not {tag}, so the update was refused.")
    if parse_version(manifest.version) <= current:
        raise UpdateError("The update would go back to an older version, so it was refused.")
    asset = manifest.assets.get(platform)
    if asset is None:
        return {
            "status": "no_build",
            "version": manifest.version,
            "message": f"Drishti {manifest.version} has no build for this computer ({platform}).",
        }
    return Found(manifest, asset, feed.download_base + f"/{feed.repo}/releases/tag/{tag}")


# -- the download -----------------------------------------------------------


def record_path(data_dir: str | Path | None = None) -> Path:
    """Where the record of the last two downloads lives."""
    base = Path(data_dir).expanduser() if data_dir is not None else Path.home() / ".drishti"
    return base / RECORD_NAME


def _read_record(path: Path) -> dict[str, Any]:
    """The record, or an empty one. A record that cannot be read is not a reason to refuse a download."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _write_record(path: Path, current: dict[str, Any], previous: dict[str, Any] | None) -> None:
    """Write beside the record and swap it in, so a half-written file is never read back."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    body = json.dumps({"schema": 1, "current": current, "previous": previous}, indent=2, sort_keys=True)
    handle, part = tempfile.mkstemp(prefix=".record-", suffix=".part", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as fh:
            fh.write(body)
        os.replace(part, path)
    except BaseException:
        try:
            os.unlink(part)
        except FileNotFoundError:
            pass
        raise


def rollback(record: Path | None = None) -> dict[str, Any]:
    """Offer the download that came before the last one.

    This is the one place where an older version is offered on purpose: a normal
    check refuses a downgrade, and this command exists because a person who has
    just installed a bad build needs the build they had. What makes it safe is
    that the file still has to match the SHA-256 recorded when its own download
    verified, so this offers a file that was already proven, not a file that
    merely exists. Nothing is installed and nothing in the record changes, so
    running it twice offers the same file.
    """
    path = Path(record) if record is not None else record_path()
    saved = _read_record(path)
    previous = saved.get("previous")
    if not isinstance(previous, dict) or not previous.get("path"):
        raise UpdateError("There is no earlier download recorded, so there is nothing to roll back to.")
    earlier = Path(str(previous["path"]))
    if not earlier.is_file():
        raise UpdateError(f"The earlier download is no longer at {earlier}, so it was not offered.")
    digest = hashlib.sha256(earlier.read_bytes()).hexdigest()
    if digest != previous.get("sha256"):
        raise UpdateError(
            "The earlier download no longer matches the SHA-256 recorded when it was verified, so it was refused."
        )
    return {
        "status": "rollback",
        "version": str(previous.get("version", "")),
        "path": str(earlier),
        "sha256": digest,
        "record": str(path),
    }


def download(
    current_version: str,
    to_dir: str | Path,
    platform: str | None = None,
    feed: Feed | None = None,
    timeout: float = TIMEOUT,
    progress: Callable[[int, int], None] | None = None,
    record: Path | None = None,
) -> dict[str, Any]:
    """Check again, then stream the installer into `to_dir`.

    The manifest's size is a hard cap while it streams, the file is kept only when
    its SHA-256 matches, and nothing is written outside `to_dir`: a download that
    fails leaves no file behind.

    A kept download is recorded so `rollback` can offer the one before it. The
    record is written only after the hash matches, so a file that failed its check
    never becomes the thing rollback offers.
    """
    feed = feed or default_feed()
    if not feed.configured:
        raise UpdateError("This build has no update feed yet, so it does not check for or download updates.")
    current = parse_version(current_version)
    platform = platform or platform_id()
    keys = load_keys(feed.keys_file)
    if not keys:
        raise UpdateError("This build has no update key, so it cannot verify updates.")
    found = _find(feed, current, platform, keys, timeout)
    if isinstance(found, dict):
        raise UpdateError(str(found["message"]))
    asset = found.asset
    record_file = Path(record) if record is not None else record_path()
    out_dir = Path(to_dir)
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    final = out_dir / asset.name
    handle, part = tempfile.mkstemp(prefix=".download-", suffix=".part", dir=out_dir)
    kept = False
    try:
        digest = hashlib.sha256()
        got = 0
        conn, resp = _open(feed, feed.asset_url(found.manifest.tag, asset.name), "application/octet-stream", timeout)
        try:
            with os.fdopen(handle, "wb") as fh:
                handle = -1
                while True:
                    try:
                        chunk = resp.read(1 << 20)
                    except (OSError, http.client.HTTPException) as exc:
                        raise UpdateError(_network_words(exc, timeout)) from None
                    if not chunk:
                        break
                    got += len(chunk)
                    if got > asset.size:
                        raise UpdateError(
                            "The download was larger than the signed manifest says, so it was refused and deleted."
                        )
                    digest.update(chunk)
                    fh.write(chunk)
                    if progress:
                        progress(got, asset.size)
        finally:
            conn.close()
        if got != asset.size:
            raise UpdateError("The download stopped early. Try again.")
        if digest.hexdigest() != asset.sha256:
            raise UpdateError(
                "The download does not match the signed manifest (SHA-256), so it was refused and deleted."
            )
        # Releases name their asset without a version (drishti-windows-x64.zip), so a
        # new download would otherwise overwrite the bytes rollback needs. Keep them
        # aside under the version they belong to, only when the names do collide.
        saved = _read_record(record_file)
        pruned: str | None = None
        note: str | None = None
        earlier = saved.get("current")
        if (
            isinstance(earlier, dict)
            and earlier.get("version") == found.manifest.version
            and earlier.get("sha256") == asset.sha256
        ):
            # The same verified version, downloaded again. Identical bytes are not a
            # version to roll back to, and a second copy of them is not worth keeping,
            # so the record keeps the version that was genuinely earlier.
            earlier = saved.get("previous")
        elif isinstance(earlier, dict) and Path(str(earlier.get("path", ""))) == final and final.exists():
            aside = final.with_name(f"{final.name}.{earlier.get('version', 'previous')}")
            os.replace(final, aside)
            earlier = {**earlier, "path": str(aside)}
            # Only the newest kept-aside copy is reachable through rollback, so the one
            # the record named before this download is now unreachable. Remove it, and
            # only it: a file the record does not name is somebody else's. A failed
            # delete is said out loud and the download still stands, because a stray
            # file is better than a broken update.
            stale = Path(str((saved.get("previous") or {}).get("path", "")))
            if (
                saved.get("previous")
                and stale.is_file()
                and stale.name.startswith(f"{final.name}.")
                and stale not in (final, aside)
            ):
                try:
                    stale.unlink()
                    pruned = str(stale)
                except OSError as exc:
                    note = f"The copy it replaced is still at {stale} ({exc.strerror or exc})."

        os.replace(part, final)
        kept = True
        try:
            _write_record(
                record_file,
                {
                    "version": found.manifest.version,
                    "tag": found.manifest.tag,
                    "name": asset.name,
                    "path": str(final),
                    "sha256": asset.sha256,
                    "size": asset.size,
                },
                earlier if isinstance(earlier, dict) else None,
            )
        except OSError as exc:
            raise UpdateError(
                f"The download was verified and kept at {final}, but the record of it could not be written "
                f"({exc.strerror or exc}), so rollback will not offer it."
            ) from None
    finally:
        if handle >= 0:
            os.close(handle)
        if not kept:
            try:
                os.unlink(part)
            except FileNotFoundError:
                pass
    out = {**found.as_json(current_version, feed), "status": "downloaded", "path": str(final)}
    if pruned:
        out["pruned"] = pruned
    if note:
        out["note"] = note
    return out


# -- the command line -------------------------------------------------------


def cmd_update(args: Any) -> int:
    """`update check|download`: one JSON object on stdout, or a sentence.

    Exit 0 for an answer of any kind, 1 for a refusal or a failure, which carries
    status error.
    """
    as_json = getattr(args, "json", False)
    current = args.current or _own_version()
    from drishti import offline

    try:
        from drishti.config import load_config

        is_offline = offline.on(load_config())
    except Exception:
        is_offline = False
    if is_offline and args.update_cmd != "rollback":
        # A rollback reads a file this machine already has; a check or a download
        # asks GitHub. The refusal names which one was refused.
        out = {
            "status": "error",
            "current": current,
            "error": offline.feature_refused(
                "the update check" if args.update_cmd == "check" else "the update download", "GitHub"
            ),
            "releases_url": Feed().releases_page,
        }
        print(json.dumps(out, sort_keys=True) if as_json else out["error"])
        return 1
    try:
        if args.update_cmd == "check":
            out = check(current, args.platform)
        elif args.update_cmd == "rollback":
            out = rollback(getattr(args, "record", None))
        else:
            report = _progress_printer() if getattr(args, "progress", False) else None
            out = download(current, args.to, args.platform, progress=report)
    except UpdateError as exc:
        # The releases page travels with the error so the app can offer "View releases".
        out = {"status": "error", "current": current, "error": str(exc), "releases_url": Feed().releases_page}
    if as_json:
        print(json.dumps(out, sort_keys=True))
    else:
        message = out.get("error") or out.get("message") or _sentence(out)
        try:
            print(message)
        except UnicodeEncodeError:
            # A Windows pipe may not be able to represent every character in a download path.
            encoding = sys.stdout.encoding
            print(message.encode(encoding, errors="backslashreplace").decode(encoding))
    return 1 if out["status"] == "error" else 0


def _progress_printer() -> Callable[[int, int], None]:
    """JSON progress lines on stderr, one per whole percent."""
    last = [-1]

    def report(got: int, total: int) -> None:
        percent = got * 100 // max(total, 1)
        if percent != last[0]:
            last[0] = percent
            print(json.dumps({"progress": got, "total": total}), file=sys.stderr, flush=True)

    return report


def _sentence(out: dict[str, Any]) -> str:
    if out["status"] == "rollback":
        return (
            f"Rolling back to Drishti {out['version']}: {out['path']} still matches the SHA-256 recorded when it "
            "was downloaded and verified. This is the one command that goes to an older version on purpose; a "
            "normal check still refuses a downgrade."
        )
    if out["status"] == "downloaded":
        sentence = f"Drishti {out['version']} downloaded and verified: {out['path']}"
        if out.get("note"):
            sentence = f"{sentence} {out['note']}"
        return sentence
    return f"Drishti {out['version']} is available (you have {out['current']}). Notes: {out['notes_url']}"


def _own_version() -> str:
    """The version of the build this module ships in."""
    from . import __version__

    return __version__


def add_parser(sub: Any) -> None:
    """Add `update check|download` to a parser's subcommands."""
    update = sub.add_parser("update", help="check GitHub for a signed newer release, or download and verify it")
    commands = update.add_subparsers(dest="update_cmd", required=True)
    for name, text in (
        ("check", "say whether a verified newer release exists (one GET)"),
        ("download", "download the installer and verify it; prints its path"),
        ("rollback", "offer the download before the last one, verified against its own record"),
    ):
        parser = commands.add_parser(name, help=text)
        parser.add_argument("--json", action="store_true", help="print one JSON object")
        parser.add_argument("--current", help="the installed version (default: this brain's)")
        parser.add_argument("--platform", choices=PLATFORMS, help="default: this computer")
        if name == "download":
            parser.add_argument("--to", required=True, metavar="DIR", help="folder for the verified file (created 0700)")
            parser.add_argument("--progress", action="store_true", help="JSON progress lines on stderr")
            parser.add_argument(
                "--record", metavar="FILE", help="where to keep the record (default: the app's folder)"
            )
        if name == "rollback":
            parser.add_argument(
                "--record", metavar="FILE", help="the record to read (default: the app's folder)"
            )
        parser.set_defaults(func=cmd_update)
