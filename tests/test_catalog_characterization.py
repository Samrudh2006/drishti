"""The model catalog as it behaves today, pinned before it is rewritten.

Almost nothing in `src/drishti/catalog.py` is covered: one test stubs `load` to
raise, and nothing else touches the parsing, the cache, the freshness rule or the
request itself. A rewrite of an uncovered module is a guess with a green suite, so
this file writes the behaviour down first, from the module as it stands.

What a person feels when this goes wrong: a catalog that says a model can see the
screen when it cannot, a cache that keeps a bad row for a day, a refresh that
throws away a working list because the network was down, and a request that sends
a key to a host that never asked for one.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from drishti import catalog


class Cfg:
    """The two things the catalog asks of a config."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = str(data_dir)

    def base_url(self, vendor: str) -> str:
        return {"openrouter": "https://openrouter.example/api/v1", "vercel": "https://ai-gateway.example/v1"}[vendor]


@pytest.fixture()
def cfg(tmp_path: Path) -> Cfg:
    return Cfg(tmp_path)


def transport(payload: object, *, status: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(payload, bytes):
            return httpx.Response(status, content=payload)
        return httpx.Response(status, json=payload)

    return httpx.MockTransport(handler)


# ------------------------------------------------------------------ the model


def test_a_model_drives_drishti_only_when_it_can_see_and_act() -> None:
    assert catalog.Model("a", "A", vision=True, tools=True).drives_drishti() is True
    assert catalog.Model("a", "A", vision=True, tools=False).drives_drishti() is False
    assert catalog.Model("a", "A", vision=False, tools=True).drives_drishti() is False


def test_a_model_defaults_to_no_context_and_not_tested() -> None:
    model = catalog.Model("a", "A", vision=False, tools=False)
    assert (model.context, model.tested) == (0, False)


def test_a_catalog_date_is_utc_to_the_minute() -> None:
    cat = catalog.Catalog("openrouter", [], 0.0, "cache")
    assert cat.date == "1970-01-01 00:00 UTC"


def test_a_catalog_filters_by_what_a_caller_needs() -> None:
    models = [
        catalog.Model("sees", "S", vision=True, tools=False),
        catalog.Model("acts", "A", vision=False, tools=True),
        catalog.Model("both", "B", vision=True, tools=True),
    ]
    cat = catalog.Catalog("openrouter", models, 0.0, "cache")
    assert [m.id for m in cat.filtered()] == ["sees", "acts", "both"]
    assert [m.id for m in cat.filtered(vision=True)] == ["sees", "both"]
    assert [m.id for m in cat.filtered(tools=True)] == ["acts", "both"]
    assert [m.id for m in cat.filtered(vision=True, tools=True)] == ["both"]


# ---------------------------------------------------------------- the parsing


def test_an_openrouter_entry_is_read_for_what_it_can_do() -> None:
    model = catalog.parse(
        "openrouter",
        {
            "data": [
                {
                    "id": "vendor/model",
                    "name": "Model",
                    "architecture": {"input_modalities": ["text", "image"], "output_modalities": ["text"]},
                    "supported_parameters": ["tools", "temperature"],
                    "context_length": 128000,
                }
            ]
        },
    )
    assert [(m.id, m.name, m.vision, m.tools, m.context) for m in model] == [
        ("vendor/model", "Model", True, True, 128000)
    ]


def test_an_entry_without_a_name_is_its_id_and_without_a_length_is_zero() -> None:
    (model,) = catalog.parse("openrouter", {"data": [{"id": "vendor/x"}]})
    assert (model.name, model.context, model.vision, model.tools) == ("vendor/x", 0, False, False)


def test_an_openrouter_entry_that_cannot_answer_in_text_is_dropped() -> None:
    body = {"data": [{"id": "a", "architecture": {"output_modalities": ["image"]}}, {"id": "b"}]}
    assert [m.id for m in catalog.parse("openrouter", body)] == ["b"]


def test_a_vercel_entry_is_read_for_what_it_can_do() -> None:
    body = {
        "data": [
            {
                "id": "v/model",
                "type": "language",
                "tags": ["vision", "tool-use"],
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "context_window": 200000,
            }
        ]
    }
    (model,) = catalog.parse("vercel", body)
    assert (model.vision, model.tools, model.context) == (True, True, 200000)


def test_a_vercel_entry_of_another_type_or_without_text_output_is_dropped() -> None:
    body = {
        "data": [
            {"id": "embed", "type": "embedding"},
            {"id": "image-only", "modalities": {"output": ["image"]}},
            {"id": "text", "type": "language"},
        ]
    }
    assert [m.id for m in catalog.parse("vercel", body)] == ["text"]


def test_an_entry_without_an_id_is_skipped_and_the_rest_sorted_by_id() -> None:
    body = {"data": [{"name": "no id"}, "not a dict", {"id": "z"}, {"id": "a"}]}
    assert [m.id for m in catalog.parse("openrouter", body)] == ["a", "z"]


def test_an_entry_that_cannot_be_read_is_skipped_rather_than_failing_the_list() -> None:
    body = {"data": [{"id": "a", "context_length": "not a number"}, {"id": "b"}]}
    assert [m.id for m in catalog.parse("openrouter", body)] == ["b"]


def test_an_answer_with_no_model_list_is_an_error() -> None:
    with pytest.raises(catalog.CatalogError, match="no model list"):
        catalog.parse("openrouter", {"data": "nope"})
    with pytest.raises(catalog.CatalogError):
        catalog.parse("openrouter", ["not", "a", "dict"])


# ------------------------------------------------------------ the tested list


def test_the_tested_list_is_read_per_vendor(tmp_path: Path) -> None:
    path = tmp_path / "tested.json"
    path.write_text(json.dumps({"models": {"openrouter": ["a", "b"], "vercel": ["c"]}}), encoding="utf-8")
    assert catalog.tested_ids("openrouter", path) == {"a", "b"}
    assert catalog.tested_ids("vercel", path) == {"c"}
    assert catalog.tested_ids("openrouter", tmp_path / "missing.json") == set()


@pytest.mark.parametrize(
    "body",
    ["not json", "[]", '{"models": []}', '{"models": {"openrouter": "a"}}', '{"models": {"openrouter": [1, "a"]}}'],
)
def test_a_tested_file_it_cannot_read_means_nothing_is_tested(tmp_path: Path, body: str) -> None:
    path = tmp_path / "tested.json"
    path.write_text(body, encoding="utf-8")
    assert catalog.tested_ids("openrouter", path) == ({"a"} if "1," in body else set())


# ------------------------------------------------------------------ the address


def test_the_catalog_lives_next_to_the_provider(cfg: Cfg) -> None:
    assert catalog.catalog_url("openrouter", cfg) == "https://openrouter.example/api/v1/models"


def test_a_vendor_with_no_public_catalog_is_refused(cfg: Cfg) -> None:
    with pytest.raises(catalog.CatalogError, match="no public catalog"):
        catalog.catalog_url("someone-else", cfg)


# ------------------------------------------------------------------ the request


def test_the_request_carries_no_key_and_no_cookie() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.headers))
        return httpx.Response(200, json={"data": []})

    catalog.fetch("https://openrouter.example/api/v1/models", httpx.MockTransport(handler))
    assert seen["user-agent"] == catalog.USER_AGENT
    assert seen["accept"] == "application/json"
    assert "authorization" not in seen
    assert "cookie" not in seen


def test_a_refused_request_names_the_host_not_the_url() -> None:
    with pytest.raises(catalog.CatalogError) as caught:
        catalog.fetch("https://openrouter.example/api/v1/models?key=secret", transport({}, status=503))
    assert "HTTP 503" in str(caught.value)
    assert "openrouter.example" in str(caught.value)
    assert "secret" not in str(caught.value)


def test_an_answer_that_is_not_json_is_an_error_that_says_so() -> None:
    with pytest.raises(catalog.CatalogError, match="not JSON"):
        catalog.fetch("https://openrouter.example/models", transport(b"<html>nope</html>"))


def test_an_answer_over_the_size_cap_is_refused_before_it_is_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(catalog, "MAX_BYTES", 10)
    with pytest.raises(catalog.CatalogError, match="larger than"):
        catalog.fetch("https://openrouter.example/models", transport({"data": [{"id": "a"}]}))


# -------------------------------------------------------------------- the cache


def test_the_cache_lives_under_the_profile_folder(cfg: Cfg, tmp_path: Path) -> None:
    assert catalog.cache_path(cfg, "vercel") == tmp_path / "catalog" / "vercel.json"


def test_a_written_cache_reads_back_without_the_tested_flag(cfg: Cfg, tmp_path: Path) -> None:
    path = catalog.cache_path(cfg, "openrouter")
    catalog._write_cache(path, 1000.0, [catalog.Model("a", "A", True, True, 4096, tested=True)])
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "fetched_at": 1000.0,
        "models": [{"id": "a", "name": "A", "vision": True, "tools": True, "context": 4096}],
    }
    fetched_at, models = catalog._read_cache(path)
    assert fetched_at == 1000.0
    assert [(m.id, m.tested) for m in models] == [("a", False)], "tested is decided at load, not stored"


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "{}",
        '{"fetched_at": 1, "models": {}}',
        '{"fetched_at": 1, "models": [{"id": "a"}]}',
        '{"fetched_at": 1, "models": [{"id": "", "name": "A", "vision": true, "tools": true, "context": 0}]}',
        '{"fetched_at": 1, "models": [{"id": "a", "name": "A", "vision": "false", "tools": true, "context": 0}]}',
        '{"fetched_at": 1, "models": [{"id": "a", "name": "A", "vision": true, "tools": true, "context": -1}]}',
        '{"fetched_at": 1, "models": [{"id": "a", "name": "A", "vision": true, "tools": true, "context": true}]}',
    ],
)
def test_a_cache_it_cannot_trust_is_no_cache(tmp_path: Path, body: str) -> None:
    path = tmp_path / "c.json"
    path.write_text(body, encoding="utf-8")
    assert catalog._read_cache(path) is None


# --------------------------------------------------------------------- the load


def test_a_fresh_cache_is_used_and_the_network_is_not_asked(cfg: Cfg) -> None:
    path = catalog.cache_path(cfg, "openrouter")
    catalog._write_cache(path, 1000.0, [catalog.Model("a", "A", True, True)])

    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError("the network was asked with a fresh cache on disk")

    cat = catalog.load("openrouter", cfg, now=lambda: 1000.0 + 60, transport=httpx.MockTransport(refuse))
    assert (cat.source, cat.fetched_at) == ("cache", 1000.0)


def test_a_cache_past_the_day_is_refreshed(cfg: Cfg) -> None:
    path = catalog.cache_path(cfg, "openrouter")
    catalog._write_cache(path, 1000.0, [catalog.Model("old", "Old", True, True)])
    cat = catalog.load(
        "openrouter",
        cfg,
        now=lambda: 1000.0 + catalog.TTL_S + 1,
        transport=transport({"data": [{"id": "new"}]}),
    )
    assert cat.source == "network"
    assert [m.id for m in cat.models] == ["new"]


def test_refresh_ignores_a_fresh_cache(cfg: Cfg) -> None:
    path = catalog.cache_path(cfg, "openrouter")
    catalog._write_cache(path, 1000.0, [catalog.Model("old", "Old", True, True)])
    cat = catalog.load(
        "openrouter", cfg, refresh=True, now=lambda: 1000.0 + 60, transport=transport({"data": [{"id": "new"}]})
    )
    assert [m.id for m in cat.models] == ["new"]


def test_a_network_failure_falls_back_to_the_stale_cache_and_says_why(cfg: Cfg) -> None:
    path = catalog.cache_path(cfg, "openrouter")
    catalog._write_cache(path, 1000.0, [catalog.Model("old", "Old", True, True)])
    cat = catalog.load("openrouter", cfg, now=lambda: 999999.0, transport=transport({}, status=500))
    assert cat.source.startswith("stale cache (network failed: HTTP 500")
    assert cat.fetched_at == 1000.0
    assert [m.id for m in cat.models] == ["old"]


def test_a_network_failure_with_no_cache_is_an_error_that_says_so(cfg: Cfg) -> None:
    with pytest.raises(catalog.CatalogError, match="no cached copy"):
        catalog.load("openrouter", cfg, transport=transport({}, status=500))


def test_a_cache_that_cannot_be_written_still_returns_the_list(cfg: Cfg, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(catalog, "_write_cache", refuse)
    cat = catalog.load("openrouter", cfg, transport=transport({"data": [{"id": "a"}]}))
    assert (cat.source, [m.id for m in cat.models]) == ("network (cache write failed)", ["a"])


def test_the_tested_list_marks_models_at_load(cfg: Cfg, tmp_path: Path) -> None:
    tested = tmp_path / "tested.json"
    tested.write_text(json.dumps({"models": {"openrouter": ["b"]}}), encoding="utf-8")
    cat = catalog.load("openrouter", cfg, transport=transport({"data": [{"id": "a"}, {"id": "b"}]}), tested_path=tested)
    assert [(m.id, m.tested) for m in cat.models] == [("a", False), ("b", True)]


def test_the_json_the_app_reads_has_the_shape_it_expects(cfg: Cfg) -> None:
    cat = catalog.load("openrouter", cfg, now=lambda: 0.0, transport=transport({"data": [{"id": "a"}]}))
    body = catalog.to_json(cat, cat.models)
    assert set(body) == {"vendor", "fetched_at", "source", "models"}
    assert body["vendor"] == "openrouter"
    assert body["fetched_at"] == "1970-01-01 00:00 UTC"
    assert body["models"][0]["id"] == "a"
