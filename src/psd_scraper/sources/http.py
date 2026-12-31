"""Polite HTTP client shared by every source: per-host rate limit, named User-Agent, retries."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from psd_scraper import __version__

logger = logging.getLogger(__name__)

USER_AGENT = f"psd-scraper/{__version__} (+https://github.com/LiamEinspahr/psd-scraper)"


class FetchError(Exception):
    """A request failed for good: a non-retryable status, or retries ran out."""

    def __init__(self, url: str, message: str, status_code: int | None = None) -> None:
        super().__init__(f"{url}: {message}")
        self.url = url
        self.status_code = status_code


@dataclass
class FetchResult:
    url: str
    status_code: int
    content: bytes
    headers: httpx.Headers
    from_cache: bool = False


def is_retryable_status(status_code: int) -> bool:
    if status_code == 429:
        return True
    if status_code >= 500:
        return True
    return False


class HttpClient:
    """Wraps `httpx.Client`.

    - Waits at least `min_interval` seconds between requests to the same host.
    - Retries network errors, 429 and 5xx with exponential backoff (`backoff`, then double),
      up to `max_attempts` requests in total, then raises `FetchError`.
    - Raises `FetchError` at once for other 4xx statuses.
    """

    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        min_interval: float = 1.0,
        max_attempts: int = 3,
        backoff: float = 1.0,
        timeout: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self.min_interval = min_interval
        self.max_attempts = max_attempts
        self.backoff = backoff
        self.clock = clock
        self.sleep = sleep
        self.last_request_at: dict[str, float] = {}
        self.client = httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        )

    def __enter__(self) -> "HttpClient":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self.client.close()

    def get(self, url: str, headers: dict[str, str] | None = None) -> FetchResult:
        host = httpx.URL(url).host
        attempt = 1
        while True:
            self.wait_for_host(host)
            problem = ""
            status_code: int | None = None
            try:
                response = self.client.get(url, headers=headers)
            except httpx.TransportError as error:
                problem = f"network error: {error}"
            else:
                status_code = response.status_code
                if status_code < 400:
                    return FetchResult(
                        url=url,
                        status_code=status_code,
                        content=response.content,
                        headers=response.headers,
                    )
                if not is_retryable_status(status_code):
                    logger.error("GET %s failed with HTTP %d", url, status_code)
                    raise FetchError(url, f"HTTP {status_code}", status_code)
                problem = f"HTTP {status_code}"

            if attempt >= self.max_attempts:
                logger.error("GET %s failed after %d attempts: %s", url, attempt, problem)
                raise FetchError(url, f"{problem} after {attempt} attempts", status_code)
            delay = self.backoff * (2 ** (attempt - 1))
            logger.warning(
                "GET %s attempt %d/%d failed (%s); retrying in %.1f s",
                url,
                attempt,
                self.max_attempts,
                problem,
                delay,
            )
            self.sleep(delay)
            attempt += 1

    def wait_for_host(self, host: str) -> None:
        """Sleep until `min_interval` has passed since the last request to `host`, then record."""
        last = self.last_request_at.get(host)
        if last is not None:
            remaining = last + self.min_interval - self.clock()
            if remaining > 0:
                self.sleep(remaining)
        self.last_request_at[host] = self.clock()
