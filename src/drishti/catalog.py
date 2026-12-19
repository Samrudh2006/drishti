"""The model list, kept honest: what a vendor offers that Drishti can actually use.

Drishti drives a model by looking at the screen and calling tools, so a model
without both is not a candidate however good it is elsewhere. Each vendor publishes
its whole list; this module reads it, keeps the models that can see and act, and
says which of them have been run against Drishti's own benchmark.

Three rules the code keeps, and each one is here for a reason:

* the request is a plain GET of a public list - no key, no cookie, a client of its
  own so no default header from a model client can ride along - and it never
  follows a redirect, because a redirect is a different host and the list was
  never a secret to begin with;
* the answer is cached for a day under the profile folder, and when the network
  fails the cache is used whatever its age, with the failure named in `source` so
  the screen can say the list may be old;
* a cached row is checked field by field before it is believed, because a row that
  says "vision": "false" would pass a truthiness test and put a blind model in
  front of a screen.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, TypeGuard

import httpx

from .config import Config

# The vendors whose model list is public enough to read without a key.
CATALOG_VENDORS = ("openrouter", "vercel")

# How long a fetched list is trusted before it is fetched again.
TTL_S = 24 * 3600
TIMEOUT = httpx.Timeout(15.0)
USER_AGENT = "drishti-catalog/1"

# The benchmark results, committed next to this module.
TESTED_FILE = Path(__file__).with_name("tested_models.json")

# A model list, not a download. Refused before it is parsed, not after.
MAX_BYTES = 16 * 1024 * 1024

# How many times the cache rename is retried, and how long between tries: on
# Windows another refresh can hold the destination open for a few milliseconds.
_RENAME_DELAYS = (0.001, 0.004, 0.016, 0.032)
_WINDOWS_BUSY = (5, 32)


class CatalogError(RuntimeError):
    """A refusal or a failure, in words a person can read."""


@dataclass
class Model:
    id: str
    name: str
    vision: bool
    tools: bool
    context: int = 0
    tested: bool = False

    def drives_drishti(self) -> bool:
        """Both halves, always: a model that cannot see cannot check its own work,
        and a model that cannot call a tool cannot do anything about it."""
        return self.vision and self.tools


@dataclass
class Catalog:
    vendor: str
    models: list[Model]
    fetched_at: float  # epoch seconds
    source: str  # network, cache, or stale cache plus the failure that sent us there

    @property
    def date(self) -> str:
        return datetime.fromtimestamp(self.fetched_at, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def filtered(self, *, vision: bool = False, tools: bool = False) -> list[Model]:
        """The models that meet what the caller needs; asking for nothing gives
        everything, which is what `drishti models` shows."""
        return [m for m in self.models if (m.vision or not vision) and (m.tools or not tools)]


# -- reading one vendor's entry ---------------------------------------------


def _read_openrouter(entry: dict[str, Any]) -> Model | None:
    """OpenRouter: modalities say what it sees, supported_parameters what it can call."""
    architecture = entry.get("architecture") or {}
    inputs = architecture.get("input_modalities") or []
    outputs = architecture.get("output_modalities") or ["text"]
    if "text" not in outputs:
        return None
    parameters = entry.get("supported_parameters") or []
    return Model(
        id=str(entry["id"]),
        name=str(entry.get("name") or entry["id"]),
        vision="image" in inputs,
        tools="tools" in parameters,
        context=int(entry.get("context_length") or 0),
    )


def _read_vercel(entry: dict[str, Any]) -> Model | None:
    """Vercel's gateway: a type, tags and the same two questions."""
    if entry.get("type", "language") != "language":
        return None
    tags = entry.get("tags") or []
    modalities = entry.get("modalities") or {}
    if "text" not in (modalities.get("output") or ["text"]):
        return None
    return Model(
        id=str(entry["id"]),
        name=str(entry.get("name") or entry["id"]),
        vision="vision" in tags or "image" in (modalities.get("input") or []),
        tools="tool-use" in tags or "tools" in (entry.get("supported_parameters") or []),
        context=int(entry.get("context_window") or 0),
    )


# Which reader answers for which vendor.
PARSERS: dict[str, Callable[[dict[str, Any]], Model | None]] = {
    "openrouter": _read_openrouter,
    "vercel": _read_vercel,
}


def parse(vendor: str, body: Any) -> list[Model]:
    """Every usable model in a vendor's answer, sorted by id.

    One unreadable entry is skipped rather than failing the list: a vendor adding a
    field shape we do not know should cost one model, not the catalog.
    """
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, list):
        raise CatalogError(f"{vendor} catalog: no model list in the answer")
    models: list[Model] = []
    for entry in data:
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        try:
            model = PARSERS[vendor](entry)
        except (TypeError, ValueError):
            continue
        if model:
            models.append(model)
    return sorted(models, key=lambda model: model.id)


# -- the benchmark list ------------------------------------------------------


def tested_ids(vendor: str, path: Path | None = None) -> set[str]:
    """The ids that passed Drishti's benchmark for `vendor`; an unreadable file
    means nothing is marked rather than everything."""
    try:
        data = json.loads((path or TESTED_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    models = data.get("models") if isinstance(data, dict) else None
    ids = models.get(vendor) if isinstance(models, dict) else None
    return {i for i in ids if isinstance(i, str)} if isinstance(ids, list) else set()


# -- the request -------------------------------------------------------------


def catalog_url(vendor: str, cfg: Config) -> str:
    """The list's address, next to the provider it belongs to."""
    if vendor not in CATALOG_VENDORS:
        raise CatalogError(f"no public catalog for {vendor!r}; pick one of: {', '.join(CATALOG_VENDORS)}")
    return f"{cfg.base_url(vendor)}/models"


def fetch(url: str, transport: httpx.BaseTransport | None = None) -> Any:
    """GET the public model list and return the parsed body.

    Only two headers go out: the user agent and an accept. `trust_env=False` keeps
    ~/.netrc credentials and proxy auth from the environment out of a request that
    has no business carrying them, and redirects are refused because the next host
    was never asked for.
    """
    with httpx.Client(
        timeout=TIMEOUT,
        transport=transport,
        follow_redirects=False,
        trust_env=False,
        headers={"user-agent": USER_AGENT, "accept": "application/json"},
    ) as client:
        response = client.get(url)
        host = httpx.URL(url).host
        if response.status_code >= 400:
            raise CatalogError(f"HTTP {response.status_code} from {host}")
        if len(response.content) > MAX_BYTES:
            raise CatalogError(f"catalog from {host} is larger than {MAX_BYTES // 2**20} MB")
        try:
            return response.json()
        except ValueError:
            raise CatalogError(f"catalog from {host} is not JSON") from None


# -- the cache ---------------------------------------------------------------


def cache_path(cfg: Config, vendor: str) -> Path:
    return Path(cfg.data_dir).expanduser() / "catalog" / f"{vendor}.json"


def _valid_cached_model(row: Any) -> bool:
    """A row is believed only when every field is the type it claims to be.

    The booleans are the point: a JSON string "false" is truthy, so a cache written
    by an older or a broken version would otherwise hand the engine a model that
    cannot see the screen. `type(...) is int` is deliberate too: `True` is an int.
    """
    return (
        isinstance(row, dict)
        and isinstance(row.get("id"), str)
        and bool(row["id"].strip())
        and isinstance(row.get("name"), str)
        and isinstance(row.get("vision"), bool)
        and isinstance(row.get("tools"), bool)
        and type(row.get("context")) is int
        and row["context"] >= 0
    )


def _read_cache(path: Path) -> tuple[float, list[Model]] | None:
    """The cached list and when it was fetched, or None when it cannot be trusted."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data["models"], list) or not all(_valid_cached_model(row) for row in data["models"]):
            return None
        models = [Model(**{k: m[k] for k in ("id", "name", "vision", "tools", "context")}) for m in data["models"]]
        return float(data["fetched_at"]), models
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _replace_cache(src: str, path: Path) -> None:
    """Put the finished file in place, retrying only the rename.

    Windows refuses the rename while another refresh holds the destination open;
    that is worth four quick retries. The download is never retried, because the
    file is already on disk.
    """
    for delay in _RENAME_DELAYS:
        try:
            os.replace(src, path)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in _WINDOWS_BUSY:
                raise
            time.sleep(delay)
    os.replace(src, path)


def _write_cache(path: Path, fetched_at: float, models: list[Model]) -> None:
    """Write the list for the next run. `tested` is left out: it is decided at load
    from the committed benchmark file, so a stale cache cannot mark a model."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{k: v for k, v in asdict(model).items() if k != "tested"} for model in models]
    # Concurrent refreshes need separate files, and Windows wants the file closed
    # before it is renamed over the old one.
    handle = tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False)
    try:
        with handle:
            json.dump({"fetched_at": fetched_at, "models": rows}, handle)
        _replace_cache(handle.name, path)
    except OSError:
        Path(handle.name).unlink(missing_ok=True)
        raise


# -- what the caller asks for ------------------------------------------------


def _is_fresh(
    cached: tuple[float, list[Model]] | None, now: float
) -> TypeGuard[tuple[float, list[Model]]]:
    """A cache is fresh while it is under a day old and not from the future."""
    if cached is None:
        return False
    return 0 <= now - cached[0] < TTL_S


def load(
    vendor: str,
    cfg: Config,
    *,
    refresh: bool = False,
    now: Callable[[], float] = time.time,
    transport: httpx.BaseTransport | None = None,
    tested_path: Path | None = None,
) -> Catalog:
    """The catalog for `vendor`: from the cache when under 24 h old (unless
    `refresh`), else from the network, else the stale cache with its date."""
    url = catalog_url(vendor, cfg)
    path = cache_path(cfg, vendor)
    cached = _read_cache(path)
    t = now()
    from drishti import offline

    if offline.on(cfg) and not (_is_fresh(cached, t) and not refresh):
        # A cached list is this machine's own file and is still served; a fetch is
        # not, and the sentence names the catalog and the reason rather than
        # reporting a network failure after the fact.
        raise CatalogError(offline.feature_refused(f"the {vendor} model catalog", "the network"))
    if _is_fresh(cached, t) and not refresh:
        cat = Catalog(vendor, cached[1], cached[0], "cache")
    else:
        try:
            models = parse(vendor, fetch(url, transport))
        except (CatalogError, httpx.HTTPError) as exc:
            reason = str(exc) if isinstance(exc, CatalogError) else type(exc).__name__
            if not cached:
                raise CatalogError(
                    f"could not fetch the {vendor} catalog ({reason}) and there is no cached copy"
                ) from None
            cat = Catalog(vendor, cached[1], cached[0], f"stale cache (network failed: {reason})")
        else:
            cat = Catalog(vendor, models, t, "network")
            try:
                _write_cache(path, t, models)
            except OSError:
                cat.source = "network (cache write failed)"
    tested = tested_ids(vendor, tested_path)
    for model in cat.models:
        model.tested = model.id in tested
    return cat


def to_json(cat: Catalog, models: list[Model]) -> dict[str, Any]:
    """The shape the app reads from `drishti models --json`."""
    return {
        "vendor": cat.vendor,
        "fetched_at": cat.date,
        "source": cat.source,
        "models": [asdict(model) for model in models],
    }
