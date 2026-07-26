"""Reading a catalogue.

Four questions that a scraped catalogue can answer and a price list cannot:

* **Price ladder** — where a brand actually places its volume, not where its
  range starts. The advertised entry price is marketing; the modal band is
  the strategy.
* **Assortment mix** — how breadth is spent across categories.
* **Colour palette** — what a season is actually made of.
* **Depth of markdown** — how much of the range is discounted, and how hard.

All of these take plain `Product` lists, so they work equally on a live scrape
or a query out of the store.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from .model import Product


@dataclass(frozen=True, slots=True)
class Band:
    low: Decimal
    high: Decimal
    count: int
    share: float

    def label(self, currency: str = "£") -> str:
        return f"{currency}{self.low:,.0f}–{currency}{self.high:,.0f}"


def price_ladder(products: list[Product], bands: int = 6) -> list[Band]:
    """Equal-width price bands across the observed range.

    Equal width, not equal count. Quantile buckets look tidier and hide exactly
    what you are looking for: a brand with 80% of its range in one narrow band
    shows up as a spike here and gets smoothed into invisibility by quantiles.
    """
    priced = [p.price for p in products if p.price is not None and p.price > 0]
    if not priced:
        return []
    lo, hi = min(priced), max(priced)
    if lo == hi:
        return [Band(lo, hi, len(priced), 1.0)]

    width = (hi - lo) / bands
    out: list[Band] = []
    for i in range(bands):
        band_lo = lo + width * i
        last = i == bands - 1
        band_hi = hi if last else lo + width * (i + 1)
        # The top band closes inclusively so the most expensive product lands
        # somewhere; every other band is half-open to avoid double-counting.
        if last:
            n = sum(1 for p in priced if band_lo <= p <= band_hi)
        else:
            n = sum(1 for p in priced if band_lo <= p < band_hi)
        out.append(Band(band_lo, band_hi, n, n / len(priced)))
    return out


def mix(products: list[Product], key: str = "category") -> list[tuple[str, int, float]]:
    """Share of range by any attribute, most common first."""
    values = [getattr(p, key) or "unclassified" for p in products]
    total = len(values) or 1
    return [(v, n, n / total) for v, n in Counter(values).most_common()]


def palette(products: list[Product], top: int = 10) -> list[tuple[str, int, float]]:
    return mix(products, "colour")[:top]


@dataclass(frozen=True, slots=True)
class MarkdownSummary:
    on_markdown: int
    total: int
    share: float
    mean_depth: float
    deepest: float

    def __str__(self) -> str:
        if not self.total:
            return "no products"
        return (f"{self.on_markdown}/{self.total} discounted "
                f"({self.share:.1%}), average {self.mean_depth:.1%}, "
                f"deepest {self.deepest:.1%}")


def markdown(products: list[Product]) -> MarkdownSummary:
    depths = [d for d in (p.discount for p in products) if d is not None]
    total = len(products)
    if not depths:
        return MarkdownSummary(0, total, 0.0, 0.0, 0.0)
    return MarkdownSummary(
        on_markdown=len(depths),
        total=total,
        share=len(depths) / total if total else 0.0,
        mean_depth=sum(depths) / len(depths),
        deepest=max(depths),
    )


def size_gaps(products: list[Product], threshold: float = 0.5) -> list[Product]:
    """Products where more than half the published sizes are out of stock.

    Read carefully this is a demand signal, not a fault report: a well-bought
    line looks exactly like this three weeks before it sells out.
    """
    out = []
    for p in products:
        avail = p.size_availability()
        if avail is not None and avail < threshold:
            out.append(p)
    return sorted(out, key=lambda p: p.size_availability() or 0)


def compare_brands(products: list[Product]) -> dict[str, dict[str, object]]:
    """Side-by-side summary, one row per brand."""
    brands: dict[str, list[Product]] = {}
    for p in products:
        brands.setdefault(p.brand, []).append(p)

    out: dict[str, dict[str, object]] = {}
    for brand, items in sorted(brands.items()):
        priced = [p.price for p in items if p.price]
        md = markdown(items)
        out[brand] = {
            "products": len(items),
            "median_price": sorted(priced)[len(priced) // 2] if priced else None,
            "min_price": min(priced) if priced else None,
            "max_price": max(priced) if priced else None,
            "categories": len({p.category for p in items if p.category}),
            "markdown_share": md.share,
            "top_colour": (palette(items, 1)[0][0] if palette(items, 1) else None),
        }
    return out
