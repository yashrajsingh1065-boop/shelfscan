"""WooCommerce Store API.

`/wp-json/wc/store/v1/products` is the public, unauthenticated read endpoint —
distinct from `/wc/v3/`, which needs a key. Plenty of scrapers reach for the
authenticated API, fail, and fall back to parsing HTML for a site that was
serving clean JSON the whole time.

Prices arrive as integer strings in minor units, with the divisor published
alongside them in `prices.currency_minor_unit`. Reading the integer as a decimal
inflates every price by a factor of 100 and the result still looks plausible on
a screen, which is what makes it dangerous.
"""

from __future__ import annotations

import json
from datetime import date

from .. import normalize
from ..model import Product, Source, Variant
from . import register


@register("woocommerce")
def parse(payload: str | bytes, source: Source) -> list[Product]:
    data = json.loads(payload)
    if isinstance(data, dict):
        data = data.get("products", [])

    out: list[Product] = []
    for item in data:
        slug = item.get("slug") or str(item.get("id", ""))
        if not slug:
            continue

        prices = item.get("prices", {}) or {}
        divisor = 10 ** int(prices.get("currency_minor_unit", 2) or 0)
        current = normalize.price(prices.get("price"))
        regular = normalize.price(prices.get("regular_price"))
        if current is not None:
            current = current / divisor
        if regular is not None:
            regular = regular / divisor

        # Woo exposes taxonomy terms as attributes; size and colour live there.
        sizes: list[str] = []
        colours: list[str] = []
        for attr in item.get("attributes", []) or []:
            name = (attr.get("name") or "").lower()
            terms = [t.get("name") for t in attr.get("terms", []) if t.get("name")]
            if "size" in name:
                sizes.extend(terms)
            elif any(k in name for k in ("colour", "color")):
                colours.extend(terms)

        variants = [
            Variant(sku=f"{slug}-{normalize.size(s)}", size=normalize.size(s),
                    colour=normalize.colour(*colours), price=current,
                    in_stock=bool(item.get("is_in_stock", True)))
            for s in sizes
        ]

        images = [img.get("src") for img in item.get("images", []) or []
                  if img.get("src")]
        desc = item.get("short_description") or item.get("description") or ""
        title = item.get("name", "")

        out.append(Product(
            brand=source.brand,
            handle=slug,
            title=title,
            url=item.get("permalink") or f"{source.url.rstrip('/')}/product/{slug}",
            price=current,
            compare_at=regular if regular and current and regular > current else None,
            currency=prices.get("currency_code") or source.currency,
            colour=normalize.colour(*colours, title, desc),
            material=normalize.material(title, desc),
            images=images,
            variants=variants,
            available=bool(item.get("is_in_stock", True)),
            seen=date.today(),
        ))
    return out


def page_urls(source: Source, pages: int = 20, per_page: int = 100) -> list[str]:
    base = source.url.rstrip("/")
    return [f"{base}/wp-json/wc/store/v1/products?per_page={per_page}&page={n}"
            for n in range(1, pages + 1)]
