"""Shopify.

Every Shopify storefront publishes `/products.json`, paginated, no key required.
It is the single most useful endpoint in e-commerce and it is almost always
left open.

Two traps worth knowing, both of which silently truncate a scrape:

* The page size caps at 250 and the *collection* endpoint stops paginating
  somewhere past a few hundred products. Reading `/products.json` at the shop
  root and paging until an empty response is the only way to get everything.
* `variants[].price` is a decimal string on the storefront JSON but an integer
  in minor units on the Admin API. Guessing wrong scales every price by 100.
  This adapter reads the storefront shape and says so.
"""

from __future__ import annotations

import json
from datetime import date, datetime

from .. import normalize
from ..model import Product, Source, Variant
from . import register


@register("shopify")
def parse(payload: str | bytes, source: Source) -> list[Product]:
    data = json.loads(payload)
    raw_products = data.get("products", data if isinstance(data, list) else [])

    out: list[Product] = []
    for item in raw_products:
        handle = item.get("handle") or str(item.get("id", ""))
        if not handle:
            continue

        variants = []
        prices, compares = [], []
        for v in item.get("variants", []):
            # Shopify names option positions, not roles. Size and colour have to
            # be recovered from the option values themselves.
            opts = [v.get(f"option{i}") for i in (1, 2, 3)]
            opts = [o for o in opts if o]
            v_size = next((normalize.size(o) for o in opts
                           if _looks_like_size(o)), None)
            v_colour = next((o for o in opts if normalize.colour(o)), None)

            v_price = normalize.price(v.get("price"))
            v_compare = normalize.price(v.get("compare_at_price"))
            if v_price is not None:
                prices.append(v_price)
            if v_compare is not None:
                compares.append(v_compare)

            variants.append(Variant(
                sku=str(v.get("sku") or v.get("id") or ""),
                size=v_size,
                colour=normalize.colour(v_colour) if v_colour else None,
                price=v_price,
                in_stock=bool(v.get("available", True)),
            ))

        images = [img.get("src") for img in item.get("images", []) if img.get("src")]
        tags = item.get("tags", [])
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]

        body = item.get("body_html") or ""
        title = item.get("title", "")

        out.append(Product(
            brand=source.brand,
            handle=handle,
            title=title,
            url=f"{source.url.rstrip('/')}/products/{handle}",
            price=min(prices) if prices else None,
            compare_at=max(compares) if compares else None,
            currency=source.currency,
            colour=normalize.colour(title, *(v.colour for v in variants), body),
            material=normalize.material(title, body, " ".join(tags)),
            images=images,
            variants=variants,
            available=any(v.in_stock for v in variants) if variants else True,
            seen=_published(item) or date.today(),
            raw_tags=list(tags),
        ))
    return out


def _looks_like_size(value: str) -> bool:
    text = value.strip().lower()
    if text in {"xxs", "xs", "s", "m", "l", "xl", "xxl", "xxxl",
                "small", "medium", "large", "one size", "os"}:
        return True
    return any(ch.isdigit() for ch in text) and len(text) <= 12


def _published(item: dict) -> date | None:
    stamp = item.get("published_at") or item.get("created_at")
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).date()
    except ValueError:
        return None


def page_urls(source: Source, pages: int = 20, limit: int = 250) -> list[str]:
    """Root-level pagination. Stop when a page comes back with no products."""
    base = source.url.rstrip("/")
    return [f"{base}/products.json?limit={limit}&page={n}"
            for n in range(1, pages + 1)]
