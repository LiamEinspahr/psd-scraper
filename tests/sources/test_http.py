import logging
from collections.abc import Callable

import httpx
import pytest

from psd_scraper.sources.http import FetchError, HttpClient


class FakeClock:
    """Stands in for time.monotonic and time.sleep: sleeping advances the clock instantly."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(handler: Callable[[httpx.Request], httpx.Response], clock: FakeClock) -> HttpClient:
    return HttpClient(
        transport=httpx.MockTransport(handler),
        min_interval=1.0,
        max_attempts=3,
        backoff=1.0,
        clock=clock.monotonic,
        sleep=clock.sleep,
    )


class Responder:
    """Returns the given status codes in order (the last one repeats) and counts calls."""

    def __init__(self, *statuses: int) -> None:
        self.statuses = list(statuses)
        self.calls = 0
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        index = self.calls
        if index >= len(self.statuses):
            index = len(self.statuses) - 1
        self.calls += 1
        status = self.statuses[index]
        if status == 200:
            return httpx.Response(200, content=b"ok")
        return httpx.Response(status, content=b"error")


def test_sends_user_agent() -> None:
    responder = Responder(200)
    client = make_client(responder, FakeClock())
    client.get("https://play.pokemonshowdown.com/data/pokedex.json")
    user_agent = responder.requests[0].headers["User-Agent"]
    assert user_agent.startswith("psd-scraper/")
    assert "https://github.com/LiamEinspahr/psd-scraper" in user_agent


def test_waits_min_interval_per_host() -> None:
    clock = FakeClock()
    client = make_client(Responder(200), clock)
    client.get("https://play.pokemonshowdown.com/data/a.json")
    assert clock.sleeps == []
    client.get("https://play.pokemonshowdown.com/data/b.json")
    assert clock.sleeps == [1.0]
    clock.now += 0.4
    client.get("https://play.pokemonshowdown.com/data/c.json")
    assert clock.sleeps == [1.0, pytest.approx(0.6)]


def test_different_hosts_not_delayed() -> None:
    clock = FakeClock()
    client = make_client(Responder(200), clock)
    client.get("https://play.pokemonshowdown.com/data/a.json")
    client.get("https://www.smogon.com/stats/")
    assert clock.sleeps == []


def test_retries_5xx_then_succeeds() -> None:
    clock = FakeClock()
    responder = Responder(503, 500, 200)
    client = make_client(responder, clock)
    result = client.get("https://play.pokemonshowdown.com/data/a.json")
    assert result.status_code == 200
    assert result.content == b"ok"
    assert result.from_cache is False
    assert responder.calls == 3
    assert clock.sleeps == [1.0, 2.0]


def test_retries_429() -> None:
    responder = Responder(429, 200)
    client = make_client(responder, FakeClock())
    result = client.get("https://play.pokemonshowdown.com/data/a.json")
    assert result.content == b"ok"
    assert responder.calls == 2


def test_gives_up_after_max_attempts_raises_fetch_error() -> None:
    responder = Responder(500)
    client = make_client(responder, FakeClock())
    with pytest.raises(FetchError) as caught:
        client.get("https://play.pokemonshowdown.com/data/a.json")
    assert caught.value.status_code == 500
    assert responder.calls == 3

    calls = []

    def network_down(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise httpx.ConnectError("connection refused", request=request)

    client = make_client(network_down, FakeClock())
    with pytest.raises(FetchError) as caught:
        client.get("https://play.pokemonshowdown.com/data/a.json")
    assert caught.value.status_code is None
    assert len(calls) == 3


def test_does_not_retry_404() -> None:
    clock = FakeClock()
    responder = Responder(404)
    client = make_client(responder, clock)
    with pytest.raises(FetchError) as caught:
        client.get("https://play.pokemonshowdown.com/data/missing.json")
    assert caught.value.status_code == 404
    assert responder.calls == 1
    assert clock.sleeps == []


def test_logs_each_retry(caplog: pytest.LogCaptureFixture) -> None:
    client = make_client(Responder(502, 503, 200), FakeClock())
    url = "https://play.pokemonshowdown.com/data/a.json"
    with caplog.at_level(logging.WARNING, logger="psd_scraper.sources.http"):
        client.get(url)
    retries = []
    for record in caplog.records:
        if record.levelno == logging.WARNING:
            retries.append(record.getMessage())
    assert len(retries) == 2
    assert url in retries[0]
    assert "502" in retries[0]
    assert "503" in retries[1]
