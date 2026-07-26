"""Source -> fetch -> parse -> classify -> store.

Kept deliberately thin. The parts worth reading are the adapters and the
normalisers; this just wires them together and stops when a page comes back
empty.
"""

from __future__ import annotations

from datetime import datetime

import yaml

from . import adapters, classify
from .adapters import shopify, woocommerce
from .fetch import Fetcher, HttpFetcher
from .model import Product, Source
from .store import Store


def load_sources(path: str) -> list[Source]:
    """Read a YAML source list.

    sources:
      - brand: Example
        url: https://example.com
        adapter: shopify
        currency: GBP
        rate_limit: 1.5
    """
    with open(path) as fh:
        raw = yaml.safe_load(fh) or {}
    return [
        Source(
            brand=item["brand"],
            url=item["url"],
            adapter=item["adapter"],
            currency=item.get("currency", "GBP"),
            options=item.get("options", {}) or {},
            rate_limit=float(item.get("rate_limit", 1.0)),
            enabled=bool(item.get("enabled", True)),
        )
        for item in raw.get("sources", [])
    ]


def _urls_for(source: Source, pages: int) -> list[str]:
    """Where to look, given the adapter."""
    if source.adapter == "shopify":
        return shopify.page_urls(source, pages=pages)
    if source.adapter == "woocommerce":
        return woocommerce.page_urls(source, pages=pages)
    listing = source.options.get("listing_urls")
    if listing:
        return list(listing)  # type: ignore[arg-type]
    return [source.url]


def scrape(source: Source, fetcher: Fetcher | None = None, *,
           pages: int = 20) -> list[Product]:
    """Read one storefront. Stops at the first page that yields nothing."""
    fetcher = fetcher or HttpFetcher()
    parser = adapters.get(source.adapter)

    found: list[Product] = []
    seen: set[str] = set()
    for url in _urls_for(source, pages):
        body = fetcher.get(url, rate_limit=source.rate_limit)
        if not body:
            break
        try:
            batch = parser(body, source)
        except (ValueError, KeyError):
            # One malformed page must not lose the pages already read.
            break
        if not batch:
            break
        for product in batch:
            if product.handle in seen:
                continue
            seen.add(product.handle)
            found.append(product)

    return classify.classify_all(found)


def scrape_all(sources: list[Source], fetcher: Fetcher | None = None, *,
               store: Store | None = None, pages: int = 20) -> list[Product]:
    fetcher = fetcher or HttpFetcher()
    everything: list[Product] = []
    for source in sources:
        if not source.enabled:
            continue
        started = datetime.now().isoformat(timespec="seconds")
        products = scrape(source, fetcher, pages=pages)
        everything.extend(products)
        if store is not None:
            store.upsert(products)
            store.record_run(source.brand, started,
                             datetime.now().isoformat(timespec="seconds"),
                             len(products))
    return everything
