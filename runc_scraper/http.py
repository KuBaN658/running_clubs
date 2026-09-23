"""HTTP client with a pause between requests and retries."""

from __future__ import annotations

import time

import httpx

from runc_scraper import __version__

USER_AGENT = f"runc-scraper/{__version__} (public results archive)"


class FetchError(Exception):
    pass


class NotFound(FetchError):
    pass


class Client:
    def __init__(self, delay: float = 1.0) -> None:
        self.delay = delay
        self._next_at = 0.0
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "ru"},
            timeout=httpx.Timeout(40.0),
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def get_text(self, url: str) -> str:
        wait = self._next_at - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return self._get_text(url)
        finally:
            self._next_at = time.monotonic() + self.delay

    def _get_text(self, url: str) -> str:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = self._client.get(url)
            except httpx.HTTPError as exc:
                last_error = exc
                time.sleep(2**attempt)
                continue
            if response.status_code == 404:
                raise NotFound(url)
            if response.status_code in {429, 500, 502, 503, 504}:
                last_error = FetchError(f"HTTP {response.status_code} for {url}")
                time.sleep(2**attempt)
                continue
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise FetchError(f"HTTP {response.status_code} for {url}") from exc
            return response.text
        raise FetchError(f"failed to fetch {url}: {last_error}")
