"""Generic HTML listing pages.

The fallback for storefronts with no API and no structured data. It is
configured rather than coded: a `Source` declares which class name marks a
product card, and the adapter walks each card for a link, a title and a price.

Deliberately built on the stdlib HTML parser. A CSS-selector library would read
more neatly, but listing markup is exactly the sort of thing that arrives
malformed — unclosed tags, stray quotes, duplicated ids — and a lenient
tokeniser degrades to "missed one card" where a stricter parser raises and
loses the page.

    Source(brand="…", url="…", adapter="html_listing",
           options={"card_class": "product-tile", "price_class": "price"})
"""

from __future__ import annotations

import re
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urljoin

from .. import normalize
from ..model import Product, Source, Variant
from . import register


# Void elements never emit an end tag. Counting them as nesting leaves the
# depth permanently unbalanced, so a card containing an <img> never closes and
# the whole page silently yields nothing.
_VOID = frozenset({"img", "br", "hr", "input", "meta", "link", "source",
                   "area", "base", "col", "embed", "param", "track", "wbr"})


class _CardParser(HTMLParser):
    def __init__(self, card_class: str, price_class: str | None) -> None:
        super().__init__(convert_charrefs=True)
        self.card_class = card_class.lower()
        self.price_class = (price_class or "price").lower()
        self.cards: list[dict] = []
        self._depth = 0          # nesting depth inside the current card
        self._cur: dict | None = None
        self._in_price = False
        self._price_depth = 0

    @staticmethod
    def _classes(attrs: list[tuple[str, str | None]]) -> str:
        for k, v in attrs:
            if k.lower() == "class":
                return (v or "").lower()
        return ""

    @staticmethod
    def _attr(attrs: list[tuple[str, str | None]], name: str) -> str | None:
        for k, v in attrs:
            if k.lower() == name:
                return v
        return None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = self._classes(attrs)

        if self.card_class in classes:
            # A new card beginning is an unambiguous end to the previous one.
            # Without this, a single unclosed tag inside one card swallows every
            # card after it, and the page quietly returns a short count rather
            # than an error.
            if self._cur is not None:
                self.cards.append(self._cur)
                self._in_price = False
            self._cur = {"href": None, "title": [], "price": [], "img": None}
            self._depth = 1
            return

        if self._cur is None:
            return

        if tag not in _VOID:
            self._depth += 1

        if tag == "a" and not self._cur["href"]:
            self._cur["href"] = self._attr(attrs, "href")
        if tag == "img" and not self._cur["img"]:
            self._cur["img"] = (self._attr(attrs, "src")
                                or self._attr(attrs, "data-src"))
        if self.price_class in classes:
            self._in_price = True
            self._price_depth = self._depth

    def handle_data(self, data: str) -> None:
        if self._cur is None:
            return
        text = data.strip()
        if not text:
            return
        if self._in_price:
            self._cur["price"].append(text)
        else:
            self._cur["title"].append(text)

    def handle_endtag(self, tag: str) -> None:
        if self._cur is None or tag in _VOID:
            return
        if self._in_price and self._depth <= self._price_depth:
            self._in_price = False
        self._depth -= 1
        if self._depth <= 0:
            self.cards.append(self._cur)
            self._cur = None
            self._in_price = False

    def close(self) -> None:
        # Listing markup is routinely malformed — an unclosed tag inside the
        # last card would otherwise discard it entirely.
        super().close()
        if self._cur is not None:
            self.cards.append(self._cur)
            self._cur = None


@register("html_listing")
def parse(payload: str | bytes, source: Source) -> list[Product]:
    text = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else payload
    card_class = str(source.options.get("card_class", "product"))
    price_class = str(source.options.get("price_class", "price"))

    parser = _CardParser(card_class, price_class)
    parser.feed(text)
    parser.close()

    out: list[Product] = []
    seen: set[str] = set()
    for card in parser.cards:
        href = card["href"]
        if not href:
            continue
        url = urljoin(source.url, href)
        handle = url.rstrip("/").rsplit("/", 1)[-1].split("?")[0]
        if not handle or handle in seen:
            continue
        seen.add(handle)

        title = " ".join(card["title"]).strip()
        price_text = " ".join(card["price"])
        # A card in markdown shows two prices: current first, was-price second.
        found = re.findall(r"[\d][\d.,]*", price_text)
        prices = [p for p in (normalize.price(f) for f in found) if p is not None]
        current = min(prices) if prices else None
        compare = max(prices) if len(prices) > 1 else None

        out.append(Product(
            brand=source.brand,
            handle=handle,
            title=title,
            url=url,
            price=current,
            compare_at=compare if compare and current and compare > current else None,
            currency=source.currency,
            colour=normalize.colour(title),
            material=normalize.material(title),
            images=[urljoin(source.url, card["img"])] if card["img"] else [],
            variants=[Variant(sku=handle)],
            seen=date.today(),
        ))
    return out
