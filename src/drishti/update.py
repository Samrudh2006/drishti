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
TODO: the timeout sentence always says "10 seconds", whatever TIMEOUT is set to.
TODO: `platform_id()` answers `system-machine` for anything it does not recognise,
      which matches no release asset instead of saying the platform is unsupported.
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
            raise UpdateError(_network_words(exc)) from None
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


def _network_words(exc: BaseException) -> str:
    if isinstance(exc, TimeoutError) or "timed out" in str(exc):
        return "GitHub did not answer within 10 seconds. Check your connection and try again."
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
                raise UpdateError(_network_words(exc)) from None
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
    """The name a release uses for this build, or `system-machine` when it has none."""
    import platform

    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    if system == "darwin" and machine in ("arm64", "aarch64"):
        return "macos-arm64"
    if system == "windows" and machine in ("amd64", "x86_64"):
        return "windows-x64"
    if system == "linux" and machine in ("x86_64", "amd64"):
        return "linux-x86_64"
    return f"{system}-{machine}"


# -- the keys a build trusts ------------------------------------------------


def load_keys(path: Path | None = None) -> list[bytes]:
    """The raw 32-byte Ed25519 public keys this build ships.

    Format: {"schema": 1, "keys": [{"id": "2026-12", "ed25519": "<base64>"}]}. A
    missing file means no keys, which means nothing can be verified; a damaged one
    is a refusal rather than a silent empty list.
    """
    path = path or KEYS_FILE
    try:
        data = json.loads(path.read_text())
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
        return {
            "current": current_version,
            "platform": platform or platform_id(),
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
        return {"status": "up_to_date", "message": "Freefall is up to date."}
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
            "message": f"Freefall {manifest.version} has no build for this computer ({platform}).",
        }
    return Found(manifest, asset, feed.download_base + f"/{feed.repo}/releases/tag/{tag}")


# -- the download -----------------------------------------------------------


def download(
    current_version: str,
    to_dir: str | Path,
    platform: str | None = None,
    feed: Feed | None = None,
    timeout: float = TIMEOUT,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Check again, then stream the installer into `to_dir`.

    The manifest's size is a hard cap while it streams, the file is kept only when
    its SHA-256 matches, and nothing is written outside `to_dir`: a download that
    fails leaves no file behind.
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
                        raise UpdateError(_network_words(exc)) from None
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
        os.replace(part, final)
        kept = True
    finally:
        if handle >= 0:
            os.close(handle)
        if not kept:
            try:
                os.unlink(part)
            except FileNotFoundError:
                pass
    return {**found.as_json(current_version, feed), "status": "downloaded", "path": str(final)}


# -- the command line -------------------------------------------------------


def cmd_update(args: Any) -> int:
    """`update check|download`: one JSON object on stdout, or a sentence.

    Exit 0 for an answer of any kind, 1 for a refusal or a failure, which carries
    status error.
    """
    as_json = getattr(args, "json", False)
    current = args.current or _own_version()
    try:
        if args.update_cmd == "check":
            out = check(current, args.platform)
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
    if out["status"] == "downloaded":
        return f"Freefall {out['version']} downloaded and verified: {out['path']}"
    return f"Freefall {out['version']} is available (you have {out['current']}). Notes: {out['notes_url']}"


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
    ):
        parser = commands.add_parser(name, help=text)
        parser.add_argument("--json", action="store_true", help="print one JSON object")
        parser.add_argument("--current", help="the installed version (default: this brain's)")
        parser.add_argument("--platform", choices=PLATFORMS, help="default: this computer")
        if name == "download":
            parser.add_argument("--to", required=True, metavar="DIR", help="folder for the verified file (created 0700)")
            parser.add_argument("--progress", action="store_true", help="JSON progress lines on stderr")
        parser.set_defaults(func=cmd_update)
