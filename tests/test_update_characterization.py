"""What the update checker does today, call by call.

`update` finds a newer release, fetches its signed manifest, proves the signature
against a public key shipped in this build, and streams the installer while
hashing it. Every refusal has a sentence the user reads, so the sentences are
pinned here word for word, together with the JSON the app consumes, the exit
codes, and what happens when the network is down or the answer is malformed.

Everything goes through a fake GitHub on 127.0.0.1 that the module already
supports for its end-to-end tests, so the real HTTP path runs: sockets, headers,
redirects, caps, and the streaming download.

`MODULE` is the one line the port changes.
"""

from __future__ import annotations

import base64
import hashlib
import importlib
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

MODULE = "drishti.update"

update = importlib.import_module(MODULE)
UpdateError = update.UpdateError
Feed = update.Feed
MANIFEST = update.MANIFEST_NAME
SIGNATURE = update.SIGNATURE_NAME


# -- a fake GitHub ----------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, dict[str, str], bytes]] = {}
    delays: dict[str, float] = {}

    def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
        self.server.requests.append(  # type: ignore[attr-defined]
            {"path": self.path, "accept": self.headers.get("Accept"), "user_agent": self.headers.get("User-Agent")}
        )
        pause = self.delays.get(self.path)
        if pause:
            time.sleep(pause)
        status, headers, body = self.routes.get(self.path, (404, {}, b"not here"))
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # The client under test gave up on this response on purpose, in the
            # timeout cases. A fake server reporting that as an unhandled
            # exception teaches everyone to ignore tracebacks in the log.
            pass

    def log_message(self, *args: Any) -> None:
        pass


class FakeGitHub:
    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, dict[str, str], bytes]] = {}
        self.delays: dict[str, float] = {}
        handler = type("Handler", (_Handler,), {"routes": self.routes, "delays": self.delays})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.server.requests = []  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    @property
    def requests(self) -> list[dict[str, str]]:
        return self.server.requests  # type: ignore[attr-defined]

    def route(self, path: str, body: bytes = b"", status: int = 200, headers: dict[str, str] | None = None) -> None:
        self.routes[path] = (status, headers or {}, body)

    def json(self, path: str, payload: Any, status: int = 200) -> None:
        self.route(path, json.dumps(payload).encode("utf-8"), status, {"Content-Type": "application/json"})

    def delay(self, path: str, seconds: float) -> None:
        self.delays[path] = seconds

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def github() -> Iterator[FakeGitHub]:
    fake = FakeGitHub()
    try:
        yield fake
    finally:
        fake.close()


# -- a signed release on the fake GitHub ------------------------------------


class Release:
    """One release, its manifest, its signature, and the installer it points at."""

    def __init__(self, github: FakeGitHub, version: str = "1.3.0", installer: bytes = b"installer bytes") -> None:
        self.github = github
        self.version = version
        self.tag = f"v{version}"
        self.installer = installer
        self.key = Ed25519PrivateKey.generate()
        self.manifest = {
            "schema": 1,
            "version": version,
            "tag": self.tag,
            "published": "2026-12-16T00:00:00Z",
            "notes_url": "https://example.invalid/notes",
            "assets": {
                "linux-x86_64": {
                    "name": "drishti-1.3.0-linux.run",
                    "sha256": hashlib.sha256(installer).hexdigest(),
                    "size": len(installer),
                }
            },
        }

    def public_key(self) -> bytes:
        return self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

    def keys_json(self, path: Path) -> Path:
        path.write_text(
            json.dumps({"schema": 1, "keys": [{"id": "2026-12", "ed25519": base64.b64encode(self.public_key()).decode()}]}),
            encoding="utf-8",
        )
        return path

    def manifest_bytes(self, manifest: dict | None = None) -> bytes:
        return json.dumps(manifest if manifest is not None else self.manifest).encode("utf-8")

    def signature(self, manifest: bytes | None = None) -> bytes:
        signed = self.manifest_bytes() if manifest is None else manifest
        return base64.b64encode(self.key.sign(signed))

    def publish(self, tmp_path: Path, manifest: dict | None = None, signature: bytes | None = None) -> Feed:
        """Serve the release list, manifest, signature and installer, and return a Feed."""
        keys = self.keys_json(tmp_path / "keys.json")
        body = self.manifest_bytes(manifest)
        signed = base64.b64encode(self.key.sign(body)) if signature is None else signature
        asset_name = json.loads(body)["assets"]["linux-x86_64"]["name"]
        self.github.json(
            self.releases_path(),
            [
                {"draft": False, "prerelease": False, "tag_name": self.tag, "assets": [{"name": MANIFEST}, {"name": SIGNATURE}]}
            ],
        )
        self.github.route(f"/{update.TEST_FEED_REPO}/releases/download/{self.tag}/{MANIFEST}", body)
        self.github.route(f"/{update.TEST_FEED_REPO}/releases/download/{self.tag}/{SIGNATURE}", signed)
        self.github.route(
            f"/{update.TEST_FEED_REPO}/releases/download/{self.tag}/{asset_name}",
            self.installer,
        )
        return Feed.loopback(self.github.base, keys_file=keys)

    def releases_path(self) -> str:
        return f"/api/repos/{update.TEST_FEED_REPO}/releases?per_page=20"


def closed_port() -> int:
    """A port on 127.0.0.1 that nothing is listening on."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return port


# -- versions ---------------------------------------------------------------


def test_a_version_is_three_numbers() -> None:
    assert update.parse_version("1.2.3") == (1, 2, 3)
    assert update.parse_version(" 0.0.0 ") == (0, 0, 0)
    assert update.parse_version("999999.1.1") == (999999, 1, 1)


@pytest.mark.parametrize("text", ["1.2", "1.2.3.4", "v1.2.3", "01.2.3", "1.2.3-rc1", "", "1.2.x", "1000000.1.1"])
def test_anything_else_is_refused_with_its_own_words(text: str) -> None:
    with pytest.raises(UpdateError) as refused:
        update.parse_version(text)
    assert str(refused.value) == f"{text!r} is not a version like 1.2.3."


def test_a_tag_is_a_version_with_a_v() -> None:
    assert update.tag_version("v1.2.3") == (1, 2, 3)
    assert update.tag_version("1.2.3") is None
    assert update.tag_version("v1.2") is None
    assert update.tag_version("") is None
    assert update.tag_version(None) is None


def test_the_platform_id_names_the_build_a_release_ships() -> None:
    assert update.platform_id("Darwin", "arm64") == "macos-arm64"
    assert update.platform_id("darwin", "aarch64") == "macos-arm64"
    assert update.platform_id("Windows", "AMD64") == "windows-x64"
    assert update.platform_id("Linux", "x86_64") == "linux-x86_64"


def test_an_unsupported_platform_is_refused_separately_from_a_missing_build() -> None:
    """A computer this project never builds for is not a missing asset in a release.

    It used to answer `plan9-mips`, which matched no asset and came back as `no_build`:
    "Drishti 1.3.0 has no build for this computer (plan9-mips)". True, and the wrong
    sentence - it sends a person looking for a file that will never be published.
    """
    with pytest.raises(update.UpdateError) as refused:
        update.platform_id("Plan9", "mips")
    assert str(refused.value) == "This computer (plan9/mips) is not a supported platform for Drishti updates."


def test_a_build_with_no_feed_still_answers_on_a_platform_it_does_not_build_for(
    github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`no_feed` comes before any question about the platform, so it must still answer.

    The build shipped today has no feed. If refusing the platform came first, every
    person on an unsupported computer would get an error where the honest answer is
    "this build does not check for updates".
    """
    monkeypatch.setattr("platform.system", lambda: "Plan9")
    monkeypatch.setattr("platform.machine", lambda: "mips")
    out = update.check("1.0.0", feed=update.Feed())
    assert out["status"] == "no_feed", out
    assert out["platform"] == "", "a platform that cannot be named was named anyway"
    assert github.requests == [], "the no-feed answer asked GitHub something"


# -- the feed ---------------------------------------------------------------


def test_a_build_with_no_feed_has_nothing_to_check_against() -> None:
    feed = Feed()
    assert update.FEED_REPO == "", "a shipped build points at no release repository until Drishti has one"
    assert feed.configured is False
    assert feed.releases_page == ""
    # The names are Drishti's, so a feed that exists one day cannot be another project's.
    assert update.MANIFEST_NAME == "drishti-update.json"
    assert update.SIGNATURE_NAME == "drishti-update.json.sig"
    assert update.USER_AGENT == "Drishti-update-check"


def test_the_urls_are_built_from_the_feed_it_was_given() -> None:
    feed = Feed(repo="drishti/releases")
    assert feed.configured is True
    assert feed.releases_api == "https://api.github.com/repos/drishti/releases/releases?per_page=20"
    assert feed.releases_page == "https://github.com/drishti/releases/releases"
    assert feed.asset_url("v1.0.0", MANIFEST) == (
        f"https://github.com/drishti/releases/releases/download/v1.0.0/{MANIFEST}"
    )


def test_a_build_with_no_feed_never_touches_the_network(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def refuse_to_open(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the update checker opened a connection with no feed configured")

    monkeypatch.setattr(update, "_open", refuse_to_open)
    monkeypatch.setattr(update, "fetch", refuse_to_open)
    monkeypatch.delenv(update.TEST_FEED_ENV, raising=False)
    said = update.check("1.0.0", "linux-x86_64")
    assert said["status"] == "no_feed"
    assert said["message"] == "This build has no update feed yet, so it does not check for or download updates."
    assert said["releases_url"] == ""
    with pytest.raises(UpdateError) as refused:
        update.download("1.0.0", tmp_path / "downloads", "linux-x86_64")
    assert str(refused.value) == said["message"]
    assert list(tmp_path.iterdir()) == []


def test_the_command_answers_no_feed_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(update.TEST_FEED_ENV, raising=False)
    assert update.cmd_update(namespace(json=True)) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["status"] == "no_feed"
    assert "no update feed yet" in said["message"]


def test_a_url_off_the_allowed_hosts_is_refused() -> None:
    feed = Feed()
    with pytest.raises(UpdateError) as refused:
        feed.check_url("https://evil.example.com/releases/download/v1/x.msi")
    assert str(refused.value) == (
        "Refused a download from https://evil.example.com: updates come only from GitHub over HTTPS."
    )
    with pytest.raises(UpdateError) as refused:
        feed.check_url("http://github.com/x")
    assert "updates come only from GitHub over HTTPS." in str(refused.value)
    with pytest.raises(UpdateError) as refused:
        feed.check_url("https://github.com:8443/x")
    assert "updates come only from GitHub over HTTPS." in str(refused.value)
    with pytest.raises(UpdateError) as refused:
        feed.check_url("https://user:pass@github.com/x")
    assert "updates come only from GitHub over HTTPS." in str(refused.value)
    feed.check_url("https://github.com/x")


def test_the_test_feed_must_be_a_port_on_this_machine() -> None:
    with pytest.raises(UpdateError) as refused:
        Feed.loopback("http://example.com:8000")
    assert str(refused.value) == (
        "DRISHTI_UPDATE_TEST_FEED must be http://127.0.0.1:PORT, got 'http://example.com:8000'"
    )
    with pytest.raises(UpdateError):
        Feed.loopback("http://127.0.0.1")
    with pytest.raises(UpdateError):
        Feed.loopback("https://127.0.0.1:8000")
    loop = Feed.loopback("http://127.0.0.1:8123/")
    assert loop.scheme == "http" and loop.allowed == frozenset({"127.0.0.1:8123"})


def test_the_test_feed_is_only_honoured_from_the_environment(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv(update.TEST_FEED_ENV, raising=False)
    assert update.default_feed() == Feed()
    monkeypatch.setenv(update.TEST_FEED_ENV, "http://127.0.0.1:8123")
    monkeypatch.delenv(update.TEST_KEYS_ENV, raising=False)
    feed = update.default_feed()
    assert feed.scheme == "http" and feed.allowed == frozenset({"127.0.0.1:8123"})
    assert capsys.readouterr().err == "note: update feed is the local test feed http://127.0.0.1:8123\n"
    monkeypatch.setenv(update.TEST_KEYS_ENV, "/tmp/keys.json")
    assert update.default_feed().keys_file == Path("/tmp/keys.json")


# -- the keys shipped in the build -----------------------------------------


def test_a_build_with_no_key_file_has_no_keys(tmp_path: Path) -> None:
    assert update.load_keys(tmp_path / "missing.json") == []


def test_a_damaged_key_file_is_refused(tmp_path: Path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(UpdateError) as refused:
        update.load_keys(broken)
    assert str(refused.value) == "This build's update key file is damaged, so no update can be verified."
    shape = tmp_path / "shape.json"
    shape.write_text(json.dumps({"keys": "nope"}), encoding="utf-8")
    with pytest.raises(UpdateError):
        update.load_keys(shape)


def test_a_key_that_is_not_an_ed25519_key_is_refused(tmp_path: Path) -> None:
    short = tmp_path / "short.json"
    short.write_text(json.dumps({"keys": [{"ed25519": base64.b64encode(b"too short").decode()}]}), encoding="utf-8")
    with pytest.raises(UpdateError) as refused:
        update.load_keys(short)
    assert str(refused.value) == "This build's update key file has a key that is not an Ed25519 public key."
    junk = tmp_path / "junk.json"
    junk.write_text(json.dumps({"keys": [{"ed25519": "not base64!!"}]}), encoding="utf-8")
    with pytest.raises(UpdateError):
        update.load_keys(junk)


def test_the_shipped_key_file_has_no_keys_yet(tmp_path: Path) -> None:
    # The file ships with an empty list, so a shipped build answers "no_key".
    assert update.load_keys() == []


# -- signatures -------------------------------------------------------------


def test_a_manifest_signed_by_the_build_key_verifies() -> None:
    key = Ed25519PrivateKey.generate()
    raw = b'{"anything":true}'
    signature = base64.b64encode(key.sign(raw))
    update.verify_signature(raw, signature, [key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)])


def test_a_signature_from_another_key_is_refused() -> None:
    signer = Ed25519PrivateKey.generate()
    other = Ed25519PrivateKey.generate()
    with pytest.raises(UpdateError) as refused:
        update.verify_signature(
            b"manifest", base64.b64encode(signer.sign(b"manifest")), [other.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)]
        )
    assert str(refused.value) == "The update is not signed by Drishti's update key, so it was refused."


def test_a_build_with_no_key_verifies_nothing() -> None:
    with pytest.raises(UpdateError) as refused:
        update.verify_signature(b"manifest", base64.b64encode(b"x" * 64), [])
    assert str(refused.value) == "This build has no update key, so no update can be verified."


@pytest.mark.parametrize("signature", [b"not base64!!", base64.b64encode(b"short").rstrip(b"=")])
def test_an_unreadable_signature_is_refused(signature: bytes) -> None:
    key = Ed25519PrivateKey.generate()
    with pytest.raises(UpdateError) as refused:
        update.verify_signature(b"manifest", signature, [key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)])
    assert str(refused.value) == "The update's signature is not readable, so the update was refused."


# -- the manifest -----------------------------------------------------------


def valid_manifest() -> dict[str, Any]:
    return {
        "schema": 1,
        "version": "1.3.0",
        "tag": "v1.3.0",
        "published": "2026-12-16T00:00:00Z",
        "notes_url": "https://example.invalid/notes",
        "assets": {
            "linux-x86_64": {"name": "drishti.run", "sha256": "a" * 64, "size": 10},
            "windows-x64": {"name": "drishti.msi", "sha256": "b" * 64, "size": 20, "publisher": "CN=Samrudh"},
            "macos-arm64": {"name": "drishti.dmg", "sha256": "c" * 64, "size": 30, "team_id": "ABCDE12345"},
        },
    }


def test_a_valid_manifest_reads_into_assets() -> None:
    parsed = update.parse_manifest(json.dumps(valid_manifest()).encode("utf-8"))
    assert (parsed.version, parsed.tag, parsed.published, parsed.notes_url) == (
        "1.3.0",
        "v1.3.0",
        "2026-12-16T00:00:00Z",
        "https://example.invalid/notes",
    )
    assert sorted(parsed.assets) == ["linux-x86_64", "macos-arm64", "windows-x64"]
    linux = parsed.assets["linux-x86_64"]
    assert (linux.platform, linux.name, linux.sha256, linux.size, linux.team_id, linux.publisher) == (
        "linux-x86_64",
        "drishti.run",
        "a" * 64,
        10,
        None,
        None,
    )
    assert parsed.assets["macos-arm64"].team_id == "ABCDE12345"


BAD = "The update's manifest is not valid, so the update was refused"


@pytest.mark.parametrize(
    "change, expected",
    [
        ({"schema": 2}, f"{BAD} (schema 2, this build reads 1)."),
        ({"schema": True}, f"{BAD} (schema True, this build reads 1)."),
        ({"version": "1.3"}, f"{BAD} (version '1.3', tag 'v1.3.0')."),
        ({"tag": "v9.9.9"}, f"{BAD} (version '1.3.0', tag 'v9.9.9')."),
        ({"published": 5}, f"{BAD} (published)."),
        ({"notes_url": None}, f"{BAD} (notes_url)."),
        ({"assets": []}, f"{BAD} (assets)."),
        ({"extra": 1}, f"{BAD} (unexpected fields)."),
    ],
)
def test_a_manifest_that_is_not_schema_one_is_refused(change: dict[str, Any], expected: str) -> None:
    manifest = {**valid_manifest(), **change}
    with pytest.raises(UpdateError) as refused:
        update.parse_manifest(json.dumps(manifest).encode("utf-8"))
    assert str(refused.value) == expected


def test_bytes_that_are_not_json_are_refused() -> None:
    with pytest.raises(UpdateError) as refused:
        update.parse_manifest(b"{not json")
    assert str(refused.value) == f"{BAD} (not JSON)."


@pytest.mark.parametrize(
    "asset, expected",
    [
        ({"name": "drishti.run"}, f"{BAD} (asset 'linux-x86_64')."),
        ({"name": "drishti.run", "sha256": "a" * 64, "size": 10, "extra": 1}, f"{BAD} (asset 'linux-x86_64')."),
        ({"name": "../escape", "sha256": "a" * 64, "size": 10}, f"{BAD} (asset name '../escape')."),
        ({"name": "a/b", "sha256": "a" * 64, "size": 10}, f"{BAD} (asset name 'a/b')."),
        ({"name": "drishti.run", "sha256": "A" * 64, "size": 10}, f"{BAD} (sha256 of drishti.run)."),
        ({"name": "drishti.run", "sha256": "a" * 64, "size": 0}, f"{BAD} (size of drishti.run)."),
        ({"name": "drishti.run", "sha256": "a" * 64, "size": 1 << 41}, f"{BAD} (size of drishti.run)."),
        ({"name": "drishti.run", "sha256": "a" * 64, "size": True}, f"{BAD} (size of drishti.run)."),
    ],
)
def test_an_asset_that_does_not_hold_up_is_refused(asset: dict[str, Any], expected: str) -> None:
    manifest = valid_manifest()
    manifest["assets"]["linux-x86_64"] = asset
    with pytest.raises(UpdateError) as refused:
        update.parse_manifest(json.dumps(manifest).encode("utf-8"))
    assert str(refused.value) == expected


def test_an_unknown_platform_in_the_manifest_is_refused() -> None:
    manifest = valid_manifest()
    manifest["assets"]["beos-x86"] = {"name": "drishti.be", "sha256": "a" * 64, "size": 1}
    with pytest.raises(UpdateError) as refused:
        update.parse_manifest(json.dumps(manifest).encode("utf-8"))
    assert str(refused.value) == f"{BAD} (asset 'beos-x86')."


@pytest.mark.parametrize(
    "platform, extra, expected",
    [
        ("macos-arm64", {"team_id": "short"}, f"{BAD} (team_id of drishti.dmg)."),
        ("windows-x64", {"publisher": ""}, f"{BAD} (publisher of drishti.msi)."),
        ("windows-x64", {"publisher": 5}, f"{BAD} (publisher of drishti.msi)."),
        ("windows-x64", {"team_id": "ABCDE12345"}, f"{BAD} (asset 'windows-x64')."),
    ],
)
def test_a_platform_field_that_does_not_hold_up_is_refused(
    platform: str, extra: dict[str, Any], expected: str
) -> None:
    manifest = valid_manifest()
    manifest["assets"][platform] = {**manifest["assets"][platform], **extra}
    with pytest.raises(UpdateError) as refused:
        update.parse_manifest(json.dumps(manifest).encode("utf-8"))
    assert str(refused.value) == expected


# -- picking a release out of the list --------------------------------------


def release(tag: str, draft: bool = False, prerelease: bool = False, assets: list[str] | None = None) -> dict[str, Any]:
    names = [MANIFEST, SIGNATURE] if assets is None else assets
    return {"tag_name": tag, "draft": draft, "prerelease": prerelease, "assets": [{"name": n} for n in names]}


def test_the_newest_newer_release_wins() -> None:
    releases = [release("v1.1.0"), release("v1.3.0"), release("v1.2.0")]
    assert update.pick_release(releases, (1, 0, 0))["tag_name"] == "v1.3.0"


def test_drafts_prereleases_old_and_equal_tags_are_skipped() -> None:
    releases = [
        release("v2.0.0", draft=True),
        release("v2.0.0", prerelease=True),
        release("v1.0.0"),
        release("v0.9.0"),
        release("not-a-tag"),
        {"tag_name": "v3.0.0"},
        release("v1.5.0", assets=[MANIFEST]),
        release("v1.4.0", assets=[SIGNATURE]),
    ]
    assert update.pick_release(releases, (1, 0, 0)) is None
    assert update.pick_release("not a list", (1, 0, 0)) is None


# -- a check over the wire --------------------------------------------------


def test_a_newer_signed_release_is_available(github: FakeGitHub, tmp_path: Path) -> None:
    feed = Release(github).publish(tmp_path)
    said = update.check("1.0.0", "linux-x86_64", feed)
    assert said["status"] == "available"
    assert said["current"] == "1.0.0" and said["version"] == "1.3.0" and said["tag"] == "v1.3.0"
    assert said["platform"] == "linux-x86_64"
    assert said["notes_url"].endswith("/releases/tag/v1.3.0")
    assert said["releases_url"] == feed.releases_page
    assert said["asset"] == {
        "name": "drishti-1.3.0-linux.run",
        "size": len(b"installer bytes"),
        "sha256": hashlib.sha256(b"installer bytes").hexdigest(),
        "team_id": None,
        "publisher": None,
    }
    # One request for the list, one for the manifest, one for the signature. No cookies, no auth.
    assert [r["path"] for r in github.requests] == [
        f"/api/repos/{update.TEST_FEED_REPO}/releases?per_page=20",
        f"/{update.TEST_FEED_REPO}/releases/download/v1.3.0/{MANIFEST}",
        f"/{update.TEST_FEED_REPO}/releases/download/v1.3.0/{SIGNATURE}",
    ]
    assert {r["user_agent"] for r in github.requests} == {update.USER_AGENT}


def test_nothing_newer_is_up_to_date(github: FakeGitHub, tmp_path: Path) -> None:
    release = Release(github)
    feed = release.publish(tmp_path)
    said = update.check("1.3.0", "linux-x86_64", feed)
    assert said["status"] == "up_to_date"
    assert said["message"] == "Drishti is up to date."


def test_a_build_with_no_key_asks_nothing(github: FakeGitHub, tmp_path: Path) -> None:
    keys = tmp_path / "empty.json"
    keys.write_text(json.dumps({"schema": 1, "keys": []}), encoding="utf-8")
    said = update.check("1.0.0", "linux-x86_64", Feed.loopback(github.base, keys_file=keys))
    assert said["status"] == "no_key"
    assert said["message"].startswith("This build has no update key, so it cannot verify updates.")
    assert github.requests == []


def test_a_release_with_no_build_for_this_computer_says_so(github: FakeGitHub, tmp_path: Path) -> None:
    feed = Release(github).publish(tmp_path)
    said = update.check("1.0.0", "windows-x64", feed)
    assert said["status"] == "no_build"
    assert said["message"] == "Drishti 1.3.0 has no build for this computer (windows-x64)."


def test_a_manifest_for_another_tag_is_refused(github: FakeGitHub, tmp_path: Path) -> None:
    release = Release(github)
    manifest = {**release.manifest, "version": "2.0.0", "tag": "v2.0.0"}
    feed = release.publish(tmp_path, manifest=manifest)
    with pytest.raises(UpdateError) as refused:
        update.check("1.0.0", "linux-x86_64", feed)
    assert str(refused.value) == "The signed manifest is for v2.0.0, not v1.3.0, so the update was refused."


def test_a_manifest_that_would_go_backwards_cannot_be_reached_through_a_check(github: FakeGitHub, tmp_path: Path) -> None:
    # Pinned as it is: "The update would go back to an older version" is unreachable.
    # A manifest's tag has to be v<version>, and the release was already picked for
    # being newer than current, so a valid manifest under a newer tag is always newer.
    # The only disagreement check() can see is the tag comparison above.
    release = Release(github)
    manifest = {**release.manifest, "version": "1.0.0", "tag": "v1.0.0"}
    feed = release.publish(tmp_path, manifest=manifest)
    with pytest.raises(UpdateError) as refused:
        update.check("1.0.0", "linux-x86_64", feed)
    assert str(refused.value) == "The signed manifest is for v1.0.0, not v1.3.0, so the update was refused."
    assert "go back to an older version" not in str(refused.value)


def test_a_signature_from_another_key_is_refused_over_the_wire(github: FakeGitHub, tmp_path: Path) -> None:
    release = Release(github)
    stranger = Ed25519PrivateKey.generate()
    feed = release.publish(tmp_path, signature=base64.b64encode(stranger.sign(release.manifest_bytes())))
    with pytest.raises(UpdateError) as refused:
        update.check("1.0.0", "linux-x86_64", feed)
    assert str(refused.value) == "The update is not signed by Drishti's update key, so it was refused."


def test_an_answer_that_is_not_json_is_refused(github: FakeGitHub, tmp_path: Path) -> None:
    feed = Release(github).publish(tmp_path)
    github.route(f"/api/repos/{update.TEST_FEED_REPO}/releases?per_page=20", b"<html>", 200)
    with pytest.raises(UpdateError) as refused:
        update.check("1.0.0", "linux-x86_64", feed)
    assert str(refused.value) == "GitHub's answer was not readable. Try again later."


@pytest.mark.parametrize(
    "status, expected",
    [
        (404, "The release or one of its files was not found on GitHub."),
        (403, "GitHub is limiting requests right now. Try again in an hour."),
        (429, "GitHub is limiting requests right now. Try again in an hour."),
        (500, "GitHub answered 500. Try again later."),
        (301, "GitHub sent a redirect without a destination."),
    ],
)
def test_an_answer_that_is_not_200_is_refused_in_words(github: FakeGitHub, tmp_path: Path, status: int, expected: str) -> None:
    feed = Release(github).publish(tmp_path)
    github.route(f"/api/repos/{update.TEST_FEED_REPO}/releases?per_page=20", b"", status)
    with pytest.raises(UpdateError) as refused:
        update.check("1.0.0", "linux-x86_64", feed)
    assert str(refused.value) == expected


def test_a_network_that_is_down_is_reported_as_down(github: FakeGitHub, tmp_path: Path) -> None:
    keys = Release(github).keys_json(tmp_path / "keys.json")
    feed = Feed.loopback(f"http://127.0.0.1:{closed_port()}", keys_file=keys)
    with pytest.raises(UpdateError) as refused:
        update.check("1.0.0", "linux-x86_64", feed, timeout=2.0)
    # A closed loopback port refuses at once on POSIX; on Windows the connect
    # waits out the timeout instead, so the timeout sentence is the honest one
    # there. Both say the same thing to a person: it did not answer.
    said = str(refused.value)
    assert said in (
        "Could not reach GitHub. Check your connection and try again.",
        "GitHub did not answer within 2 seconds. Check your connection and try again.",
    ), said


def test_a_slow_answer_is_reported_in_seconds(github: FakeGitHub) -> None:
    github.route("/slow", b"later")
    github.delay("/slow", 0.5)
    feed = Feed.loopback(github.base)
    with pytest.raises(UpdateError) as refused:
        update.fetch(feed, f"{github.base}/slow", 1024, timeout=0.05)
    # The sentence names the timeout it was actually given, so a person reading it
    # is not told ten seconds when the code waited five hundredths of one.
    said = str(refused.value)
    assert said == "GitHub did not answer within 0.05 seconds. Check your connection and try again.", said
    assert "10 seconds" not in said


def test_a_body_larger_than_the_cap_is_refused(github: FakeGitHub) -> None:
    github.route("/big", b"x" * 5000)
    feed = Feed.loopback(github.base)
    assert update.fetch(feed, f"{github.base}/big", 5000) == b"x" * 5000
    with pytest.raises(UpdateError) as refused:
        update.fetch(feed, f"{github.base}/big", 4999)
    assert str(refused.value) == "A file from GitHub was larger than allowed, so it was refused."


def test_a_redirect_inside_the_allowed_hosts_is_followed(github: FakeGitHub) -> None:
    github.route("/from", b"", 302, {"Location": "/to"})
    github.route("/to", b"payload")
    feed = Feed.loopback(github.base)
    assert update.fetch(feed, f"{github.base}/from", 1024) == b"payload"


def test_a_redirect_off_the_allowed_hosts_is_refused(github: FakeGitHub) -> None:
    github.route("/away", b"", 302, {"Location": "http://evil.example.com/installer"})
    feed = Feed.loopback(github.base)
    with pytest.raises(UpdateError) as refused:
        update.fetch(feed, f"{github.base}/away", 1024)
    assert str(refused.value).startswith("Refused a download from http://evil.example.com")


def test_too_many_redirects_is_refused(github: FakeGitHub) -> None:
    github.route("/loop", b"", 302, {"Location": "/loop"})
    feed = Feed.loopback(github.base)
    with pytest.raises(UpdateError) as refused:
        update.fetch(feed, f"{github.base}/loop", 1024)
    assert str(refused.value) == "Too many redirects from GitHub."


# -- the download -----------------------------------------------------------


def test_a_download_is_streamed_verified_and_kept(github: FakeGitHub, tmp_path: Path) -> None:
    release = Release(github)
    feed = release.publish(tmp_path)
    seen: list[tuple[int, int]] = []
    out = tmp_path / "downloads"
    said = update.download("1.0.0", out, "linux-x86_64", feed, progress=lambda got, total: seen.append((got, total)))
    assert said["status"] == "downloaded"
    assert said["path"] == str(out / "drishti-1.3.0-linux.run")
    assert (out / "drishti-1.3.0-linux.run").read_bytes() == b"installer bytes"
    if os.name != "nt":  # Windows has no POSIX mode bits to check
        assert out.stat().st_mode & 0o777 == 0o700
    assert seen == [(len(b"installer bytes"), len(b"installer bytes"))]
    assert sorted(p.name for p in out.iterdir()) == ["drishti-1.3.0-linux.run"]


def test_a_download_that_does_not_match_its_hash_is_deleted(github: FakeGitHub, tmp_path: Path) -> None:
    release = Release(github)
    manifest = json.loads(json.dumps(release.manifest))
    manifest["assets"]["linux-x86_64"]["sha256"] = "d" * 64
    feed = release.publish(tmp_path, manifest=manifest)
    out = tmp_path / "downloads"
    with pytest.raises(UpdateError) as refused:
        update.download("1.0.0", out, "linux-x86_64", feed)
    assert str(refused.value) == (
        "The download does not match the signed manifest (SHA-256), so it was refused and deleted."
    )
    assert list(out.iterdir()) == []


def test_a_download_larger_than_the_manifest_says_is_deleted(github: FakeGitHub, tmp_path: Path) -> None:
    release = Release(github, installer=b"x" * 40)
    manifest = json.loads(json.dumps(release.manifest))
    manifest["assets"]["linux-x86_64"]["size"] = 10
    feed = release.publish(tmp_path, manifest=manifest)
    out = tmp_path / "downloads"
    with pytest.raises(UpdateError) as refused:
        update.download("1.0.0", out, "linux-x86_64", feed)
    assert str(refused.value) == (
        "The download was larger than the signed manifest says, so it was refused and deleted."
    )
    assert list(out.iterdir()) == []


def test_a_download_that_stops_early_is_deleted(github: FakeGitHub, tmp_path: Path) -> None:
    release = Release(github, installer=b"x" * 40)
    manifest = json.loads(json.dumps(release.manifest))
    manifest["assets"]["linux-x86_64"]["size"] = 400
    feed = release.publish(tmp_path, manifest=manifest)
    out = tmp_path / "downloads"
    with pytest.raises(UpdateError) as refused:
        update.download("1.0.0", out, "linux-x86_64", feed)
    assert str(refused.value) == "The download stopped early. Try again."
    assert list(out.iterdir()) == []


def test_downloading_when_there_is_nothing_newer_refuses_with_its_reason(github: FakeGitHub, tmp_path: Path) -> None:
    release = Release(github)
    feed = release.publish(tmp_path)
    with pytest.raises(UpdateError) as refused:
        update.download("1.3.0", tmp_path / "downloads", "linux-x86_64", feed)
    assert str(refused.value) == "Drishti is up to date."


def test_downloading_with_no_key_refuses_before_asking(github: FakeGitHub, tmp_path: Path) -> None:
    keys = tmp_path / "empty.json"
    keys.write_text(json.dumps({"schema": 1, "keys": []}), encoding="utf-8")
    with pytest.raises(UpdateError) as refused:
        update.download("1.0.0", tmp_path / "downloads", "linux-x86_64", Feed.loopback(github.base, keys_file=keys))
    assert str(refused.value) == "This build has no update key, so it cannot verify updates."
    assert github.requests == []


# -- the command line -------------------------------------------------------


def namespace(**overrides: Any) -> Any:
    fields = {"json": False, "current": "1.0.0", "update_cmd": "check", "platform": "linux-x86_64", "to": "", "progress": False}
    fields.update(overrides)
    return type("Args", (), fields)()


def test_the_parser_takes_check_and_download() -> None:
    import argparse

    parser = argparse.ArgumentParser(prog="drishti")
    subs = parser.add_subparsers(dest="cmd", required=True)
    update.add_parser(subs)
    check = parser.parse_args(["update", "check", "--json", "--current", "1.0.0", "--platform", "linux-x86_64"])
    assert (check.update_cmd, check.json, check.current, check.platform) == ("check", True, "1.0.0", "linux-x86_64")
    assert check.func is update.cmd_update
    download = parser.parse_args(["update", "download", "--to", "/tmp/x"])
    assert (download.update_cmd, download.to, download.json) == ("download", "/tmp/x", False)
    with pytest.raises(SystemExit):
        parser.parse_args(["update", "download"])


def test_the_command_prints_one_json_object_and_exits_zero(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    release = Release(github)
    feed = release.publish(tmp_path)
    monkeypatch.setenv(update.TEST_FEED_ENV, github.base)
    monkeypatch.setenv(update.TEST_KEYS_ENV, str(feed.keys_file))
    assert update.cmd_update(namespace(json=True)) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["status"] == "available" and said["version"] == "1.3.0"


def test_the_command_prints_a_sentence_when_it_is_not_json(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    release = Release(github)
    feed = release.publish(tmp_path)
    monkeypatch.setenv(update.TEST_FEED_ENV, github.base)
    monkeypatch.setenv(update.TEST_KEYS_ENV, str(feed.keys_file))
    assert update.cmd_update(namespace()) == 0
    out = capsys.readouterr()
    assert out.out.strip() == (
        "Drishti 1.3.0 is available (you have 1.0.0). Notes: "
        f"{feed.download_base}/{update.TEST_FEED_REPO}/releases/tag/v1.3.0"
    )


def test_a_failure_is_status_error_and_exit_one(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    release = Release(github)
    feed = release.publish(tmp_path)
    github.route(f"/api/repos/{update.TEST_FEED_REPO}/releases?per_page=20", b"", 500)
    monkeypatch.setenv(update.TEST_FEED_ENV, github.base)
    monkeypatch.setenv(update.TEST_KEYS_ENV, str(feed.keys_file))
    assert update.cmd_update(namespace(json=True)) == 1
    said = json.loads(capsys.readouterr().out)
    assert said["status"] == "error"
    assert said["error"] == "GitHub answered 500. Try again later."
    assert said["current"] == "1.0.0"
    assert said["releases_url"] == Feed().releases_page


def test_a_download_from_the_command_prints_its_path(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    release = Release(github)
    feed = release.publish(tmp_path)
    monkeypatch.setenv(update.TEST_FEED_ENV, github.base)
    monkeypatch.setenv(update.TEST_KEYS_ENV, str(feed.keys_file))
    out = tmp_path / "downloads"
    assert update.cmd_update(namespace(update_cmd="download", to=str(out), json=True, progress=True)) == 0
    captured = capsys.readouterr()
    said = json.loads(captured.out)
    assert said["status"] == "downloaded" and said["path"] == str(out / "drishti-1.3.0-linux.run")
    progress = [json.loads(line) for line in captured.err.splitlines() if line.startswith("{")]
    assert progress == [{"progress": len(b"installer bytes"), "total": len(b"installer bytes")}]


def test_the_command_defaults_to_this_builds_version(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    release = Release(github)
    feed = release.publish(tmp_path)
    monkeypatch.setenv(update.TEST_FEED_ENV, github.base)
    monkeypatch.setenv(update.TEST_KEYS_ENV, str(feed.keys_file))
    assert update.cmd_update(namespace(json=True, current=None)) == 0
    said = json.loads(capsys.readouterr().out)
    # The running build's own version, which is the package this module ships in.
    package = importlib.import_module(MODULE.split(".")[0])
    assert said["current"] == package.__version__


def test_the_sentence_for_a_download_names_the_file() -> None:
    assert update._sentence({"status": "downloaded", "version": "1.3.0", "path": "/tmp/x/drishti.run"}) == (
        "Drishti 1.3.0 downloaded and verified: /tmp/x/drishti.run"
    )


# -- the record, and rollback -----------------------------------------------


def _manifest_for(release: Release, name: str, installer: bytes) -> dict[str, Any]:
    """The same release, pointing at an asset with another name and another installer."""
    manifest = json.loads(json.dumps(release.manifest))
    manifest["assets"]["linux-x86_64"] = {
        "name": name,
        "sha256": hashlib.sha256(installer).hexdigest(),
        "size": len(installer),
    }
    return manifest


def test_a_failed_download_leaves_no_record(github: FakeGitHub, tmp_path: Path) -> None:
    release = Release(github)
    manifest = json.loads(json.dumps(release.manifest))
    manifest["assets"]["linux-x86_64"]["sha256"] = "d" * 64
    feed = release.publish(tmp_path, manifest=manifest)
    record = tmp_path / "state" / "update-record.json"
    with pytest.raises(UpdateError):
        update.download("1.0.0", tmp_path / "downloads", "linux-x86_64", feed, record=record)
    # A file that failed its check must never become the thing rollback offers.
    assert not record.exists()


def test_a_verified_download_is_recorded_and_rollback_offers_the_one_before(github: FakeGitHub, tmp_path: Path) -> None:
    out = tmp_path / "downloads"
    record = tmp_path / "state" / "update-record.json"
    first = Release(github, version="1.3.0")
    update.download("1.0.0", out, "linux-x86_64", first.publish(tmp_path), record=record)
    second = Release(github, version="1.4.0", installer=b"installer bytes v2")
    manifest = _manifest_for(second, "drishti-1.4.0-linux.run", b"installer bytes v2")
    update.download("1.3.0", out, "linux-x86_64", second.publish(tmp_path, manifest=manifest), record=record)

    saved = json.loads(record.read_text(encoding="utf-8"))
    assert saved["current"]["version"] == "1.4.0"
    assert saved["previous"]["version"] == "1.3.0"

    said = update.rollback(record)
    assert said["status"] == "rollback"
    assert said["version"] == "1.3.0"
    assert said["path"] == str(out / "drishti-1.3.0-linux.run")
    assert said["sha256"] == hashlib.sha256(b"installer bytes").hexdigest()
    # Nothing is installed and nothing in the record moves, so a second run offers the same file.
    assert update.rollback(record) == said


def test_rollback_with_no_record_refuses_with_its_reason(tmp_path: Path) -> None:
    with pytest.raises(UpdateError) as refused:
        update.rollback(tmp_path / "state" / "update-record.json")
    assert str(refused.value) == "There is no earlier download recorded, so there is nothing to roll back to."


def test_rollback_refuses_when_the_recorded_file_is_gone(github: FakeGitHub, tmp_path: Path) -> None:
    out = tmp_path / "downloads"
    record = tmp_path / "state" / "update-record.json"
    first = Release(github, version="1.3.0")
    update.download("1.0.0", out, "linux-x86_64", first.publish(tmp_path), record=record)
    second = Release(github, version="1.4.0", installer=b"installer bytes v2")
    manifest = _manifest_for(second, "drishti-1.4.0-linux.run", b"installer bytes v2")
    update.download("1.3.0", out, "linux-x86_64", second.publish(tmp_path, manifest=manifest), record=record)
    (out / "drishti-1.3.0-linux.run").unlink()
    with pytest.raises(UpdateError) as refused:
        update.rollback(record)
    assert str(refused.value) == (
        f"The earlier download is no longer at {out / 'drishti-1.3.0-linux.run'}, so it was not offered."
    )


def test_rollback_refuses_a_file_that_no_longer_matches_its_record(github: FakeGitHub, tmp_path: Path) -> None:
    out = tmp_path / "downloads"
    record = tmp_path / "state" / "update-record.json"
    first = Release(github, version="1.3.0")
    update.download("1.0.0", out, "linux-x86_64", first.publish(tmp_path), record=record)
    second = Release(github, version="1.4.0", installer=b"installer bytes v2")
    manifest = _manifest_for(second, "drishti-1.4.0-linux.run", b"installer bytes v2")
    update.download("1.3.0", out, "linux-x86_64", second.publish(tmp_path, manifest=manifest), record=record)
    (out / "drishti-1.3.0-linux.run").write_bytes(b"something else")
    with pytest.raises(UpdateError) as refused:
        update.rollback(record)
    assert str(refused.value) == (
        "The earlier download no longer matches the SHA-256 recorded when it was verified, so it was refused."
    )


def test_a_second_download_of_the_same_name_keeps_the_earlier_bytes(github: FakeGitHub, tmp_path: Path) -> None:
    """The real asset is drishti-windows-x64.zip, a name with no version in it."""
    out = tmp_path / "downloads"
    record = tmp_path / "state" / "update-record.json"
    first = Release(github, version="1.3.0")
    update.download("1.0.0", out, "linux-x86_64", first.publish(tmp_path), record=record)
    second = Release(github, version="1.4.0", installer=b"installer bytes v2")
    manifest = _manifest_for(second, "drishti-1.3.0-linux.run", b"installer bytes v2")
    update.download("1.3.0", out, "linux-x86_64", second.publish(tmp_path, manifest=manifest), record=record)

    assert (out / "drishti-1.3.0-linux.run").read_bytes() == b"installer bytes v2"
    assert (out / "drishti-1.3.0-linux.run.1.3.0").read_bytes() == b"installer bytes"
    said = update.rollback(record)
    assert said["version"] == "1.3.0"
    assert said["path"] == str(out / "drishti-1.3.0-linux.run.1.3.0")
    assert said["sha256"] == hashlib.sha256(b"installer bytes").hexdigest()


def test_the_rollback_sentence_says_what_it_is_doing_and_why_it_is_allowed() -> None:
    said = {
        "status": "rollback",
        "version": "1.3.0",
        "path": "/downloads/drishti-1.3.0-linux.run",
        "sha256": "a" * 64,
        "record": "/state/update-record.json",
    }
    sentence = update._sentence(said)
    assert sentence == (
        "Rolling back to Drishti 1.3.0: /downloads/drishti-1.3.0-linux.run still matches the SHA-256 recorded "
        "when it was downloaded and verified. This is the one command that goes to an older version on purpose; "
        "a normal check still refuses a downgrade."
    )


def test_downloading_the_same_version_twice_leaves_one_copy_and_the_real_earlier_one(
    github: FakeGitHub, tmp_path: Path
) -> None:
    """Two identical hashes are not a version to roll back to, and are not worth two files."""
    out = tmp_path / "downloads"
    record = tmp_path / "state" / "update-record.json"
    first = Release(github, version="1.3.0")
    update.download("1.0.0", out, "linux-x86_64", first.publish(tmp_path), record=record)
    second = Release(github, version="1.4.0", installer=b"installer bytes v2")
    manifest = _manifest_for(second, "drishti-1.3.0-linux.run", b"installer bytes v2")
    feed = second.publish(tmp_path, manifest=manifest)
    update.download("1.3.0", out, "linux-x86_64", feed, record=record)
    update.download("1.3.0", out, "linux-x86_64", feed, record=record)

    saved = json.loads(record.read_text(encoding="utf-8"))
    assert saved["current"]["version"] == "1.4.0"
    assert saved["previous"]["version"] == "1.3.0", "the same version must not become its own predecessor"
    assert sorted(p.name for p in out.iterdir()) == ["drishti-1.3.0-linux.run", "drishti-1.3.0-linux.run.1.3.0"]
    said = update.rollback(record)
    assert said["version"] == "1.3.0"
    assert said["sha256"] == hashlib.sha256(b"installer bytes").hexdigest()


def test_a_new_aside_removes_the_one_the_record_named_before(github: FakeGitHub, tmp_path: Path) -> None:
    """Only the newest kept-aside copy is reachable, so the older one is removed, and only it."""
    out = tmp_path / "downloads"
    record = tmp_path / "state" / "update-record.json"
    name = "drishti-windows-x64.zip"
    (tmp_path / "mine.zip").write_bytes(b"not the updater's file")
    for version, body in (("1.3.0", b"v1"), ("1.4.0", b"v2"), ("1.5.0", b"v3")):
        release = Release(github, version=version, installer=body)
        manifest = _manifest_for(release, name, body)
        update.download("1.0.0", out, "linux-x86_64", release.publish(tmp_path, manifest=manifest), record=record)

    assert sorted(p.name for p in out.iterdir()) == [name, f"{name}.1.4.0"], "one aside, the newest one"
    said = update.rollback(record)
    assert said["version"] == "1.4.0"
    assert said["path"] == str(out / f"{name}.1.4.0")
    assert (tmp_path / "mine.zip").read_bytes() == b"not the updater's file", "a file the record never named is left alone"


def test_a_failed_prune_is_said_and_the_download_stands(
    github: FakeGitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "downloads"
    record = tmp_path / "state" / "update-record.json"
    name = "drishti-windows-x64.zip"
    for version, body in (("1.3.0", b"v1"), ("1.4.0", b"v2")):
        release = Release(github, version=version, installer=body)
        manifest = _manifest_for(release, name, body)
        update.download("1.0.0", out, "linux-x86_64", release.publish(tmp_path, manifest=manifest), record=record)

    def refuse(self: Path, missing_ok: bool = False) -> None:
        raise OSError(13, "Permission denied")

    monkeypatch.setattr(Path, "unlink", refuse)
    third = Release(github, version="1.5.0", installer=b"v3")
    manifest = _manifest_for(third, name, b"v3")
    said = update.download("1.0.0", out, "linux-x86_64", third.publish(tmp_path, manifest=manifest), record=record)
    assert said["status"] == "downloaded"
    assert said["path"] == str(out / name)
    assert said["note"] == f"The copy it replaced is still at {out / (name + '.1.3.0')} (Permission denied)."
    assert update._sentence(said).endswith(said["note"])
    assert (out / (name + ".1.3.0")).exists(), "the file it could not remove is still there"
