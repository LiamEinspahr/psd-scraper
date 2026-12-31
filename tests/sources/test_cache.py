from collections.abc import Callable
from pathlib import Path

import httpx

from psd_scraper.sources.cache import DiskCache
from psd_scraper.sources.http import HttpClient

URL = "https://play.pokemonshowdown.com/data/pokedex.json"
LAST_MODIFIED = "Wed, 30 Dec 2026 12:00:00 GMT"


def make_client(handler: Callable[[httpx.Request], httpx.Response], root: Path) -> HttpClient:
    return HttpClient(
        transport=httpx.MockTransport(handler),
        min_interval=0.0,
        cache=DiskCache(root),
    )


class Server:
    """Serves `body` with the given validators. Answers 304 when If-None-Match matches."""

    def __init__(self, body: bytes, etag: str | None, last_modified: str | None) -> None:
        self.body = body
        self.etag = etag
        self.last_modified = last_modified
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.etag is not None and request.headers.get("If-None-Match") == self.etag:
            return httpx.Response(304)
        headers = {}
        if self.etag is not None:
            headers["ETag"] = self.etag
        if self.last_modified is not None:
            headers["Last-Modified"] = self.last_modified
        return httpx.Response(200, content=self.body, headers=headers)


def test_stores_body_and_validators(tmp_path: Path) -> None:
    client = make_client(Server(b"{}", '"abc"', LAST_MODIFIED), tmp_path)
    client.get(URL)
    entry = DiskCache(tmp_path).get(URL)
    assert entry is not None
    assert entry.content == b"{}"
    assert entry.etag == '"abc"'
    assert entry.last_modified == LAST_MODIFIED


def test_sends_if_none_match_and_if_modified_since(tmp_path: Path) -> None:
    server = Server(b"{}", '"abc"', LAST_MODIFIED)
    client = make_client(server, tmp_path)
    client.get(URL)
    assert "If-None-Match" not in server.requests[0].headers
    client.get(URL)
    assert server.requests[1].headers["If-None-Match"] == '"abc"'
    assert server.requests[1].headers["If-Modified-Since"] == LAST_MODIFIED


def test_304_returns_cached_body_from_cache_true(tmp_path: Path) -> None:
    client = make_client(Server(b'{"a":1}', '"abc"', LAST_MODIFIED), tmp_path)
    first = client.get(URL)
    assert first.from_cache is False
    second = make_client(Server(b"ignored", '"abc"', LAST_MODIFIED), tmp_path).get(URL)
    assert second.from_cache is True
    assert second.content == b'{"a":1}'


def test_200_replaces_cache_entry(tmp_path: Path) -> None:
    make_client(Server(b"one", '"v1"', LAST_MODIFIED), tmp_path).get(URL)
    result = make_client(Server(b"two", '"v2"', None), tmp_path).get(URL)
    assert result.from_cache is False
    assert result.content == b"two"
    entry = DiskCache(tmp_path).get(URL)
    assert entry is not None
    assert entry.content == b"two"
    assert entry.etag == '"v2"'
    assert entry.last_modified is None


def test_no_validators_no_conditional_headers(tmp_path: Path) -> None:
    server = Server(b"{}", None, None)
    client = make_client(server, tmp_path)
    client.get(URL)
    result = client.get(URL)
    assert result.from_cache is False
    assert "If-None-Match" not in server.requests[1].headers
    assert "If-Modified-Since" not in server.requests[1].headers


def test_cache_paths_stay_inside_root(tmp_path: Path) -> None:
    cache = DiskCache(tmp_path / "cache")
    urls = [
        "https://example.com/../../escape.txt",
        "https://example.com/a/%2e%2e/%2e%2e/b",
        "https://example.com/dir/",
        "https://example.com/stats?month=2026-11&format=a:b",
    ]
    for url in urls:
        cache.put(url, b"x", None, None)
        entry = cache.get(url)
        assert entry is not None
        assert entry.content == b"x"
    root = (tmp_path / "cache").resolve()
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert path.resolve().is_relative_to(root)
