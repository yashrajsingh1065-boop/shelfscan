"""Polite fetching.

Reading a public catalogue is a reasonable thing to do. Hammering someone's
storefront while you do it is not, and it is also the fastest way to get
blocked, which makes courtesy and self-interest point the same direction.

This module enforces, per host:

* `robots.txt`, honoured including `Crawl-delay`
* a minimum gap between requests, never less than the configured rate limit
* exponential backoff with jitter on 429 and 5xx, respecting `Retry-After`
* a real, identifying User-Agent — anonymous traffic is what gets banned

`Fetcher` is an interface with two implementations: `HttpFetcher` for real use
and `FixtureFetcher`, which serves recorded payloads from disk. Every parser
test runs against the second one, so the suite needs no network and cannot
fail because a site redesigned overnight.
"""

from __future__ import annotations

import random
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

USER_AGENT = (
    "shelfscan/0.1 (+https://github.com/yashrajsingh1065-boop/shelfscan) "
    "public catalogue reader"
)


class Fetcher(Protocol):
    def get(self, url: str, *, rate_limit: float = 1.0) -> str | None:
        """Return the body, or None if it could not be retrieved."""
        ...


class FixtureFetcher:
    """Serves recorded payloads. Used by the whole test suite."""

    def __init__(self, mapping: dict[str, str | Path]) -> None:
        self.mapping = mapping
        self.calls: list[str] = []

    def get(self, url: str, *, rate_limit: float = 1.0) -> str | None:
        self.calls.append(url)
        value = self.mapping.get(url)
        if value is None:
            return None
        path = Path(value)
        return path.read_text() if path.exists() else str(value)


class HttpFetcher:
    def __init__(self, *, obey_robots: bool = True, timeout: float = 20.0,
                 max_retries: int = 3, user_agent: str = USER_AGENT) -> None:
        self.obey_robots = obey_robots
        self.timeout = timeout
        self.max_retries = max_retries
        self.user_agent = user_agent
        self._last_hit: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | None] = {}

    # -- courtesy ----------------------------------------------------------

    def _robots_for(self, url: str) -> RobotFileParser | None:
        host = urlparse(url).netloc
        if host in self._robots:
            return self._robots[host]
        parsed = urlparse(url)
        rp = RobotFileParser()
        rp.set_url(f"{parsed.scheme}://{host}/robots.txt")
        try:
            rp.read()
        except (urllib.error.URLError, OSError, ValueError):
            rp = None  # no robots.txt served: proceed, but still rate-limit
        self._robots[host] = rp
        return rp

    def _allowed(self, url: str) -> bool:
        if not self.obey_robots:
            return True
        rp = self._robots_for(url)
        return True if rp is None else rp.can_fetch(self.user_agent, url)

    def _wait(self, url: str, rate_limit: float) -> None:
        host = urlparse(url).netloc
        delay = rate_limit
        rp = self._robots_for(url) if self.obey_robots else None
        if rp is not None:
            declared = rp.crawl_delay(self.user_agent)
            if declared:
                delay = max(delay, float(declared))
        last = self._last_hit.get(host)
        if last is not None:
            gap = time.monotonic() - last
            if gap < delay:
                time.sleep(delay - gap)
        self._last_hit[host] = time.monotonic()

    # -- request -----------------------------------------------------------

    def get(self, url: str, *, rate_limit: float = 1.0) -> str | None:
        if not self._allowed(url):
            return None

        for attempt in range(self.max_retries + 1):
            self._wait(url, rate_limit)
            req = urllib.request.Request(
                url,
                headers={"User-Agent": self.user_agent,
                         "Accept": "application/json, text/html;q=0.9"},
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    charset = resp.headers.get_content_charset() or "utf-8"
                    return resp.read().decode(charset, "replace")
            except urllib.error.HTTPError as exc:
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    time.sleep(self._backoff(attempt, exc.headers.get("Retry-After")))
                    continue
                return None
            except (urllib.error.URLError, TimeoutError, OSError):
                if attempt < self.max_retries:
                    time.sleep(self._backoff(attempt, None))
                    continue
                return None
        return None

    @staticmethod
    def _backoff(attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(60.0, float(retry_after))
            except ValueError:
                pass
        # jitter matters: without it every worker retries on the same tick
        return min(30.0, (2 ** attempt) + random.uniform(0, 1))
