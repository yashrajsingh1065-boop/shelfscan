"""JSON-LD (schema.org Product).

The most portable adapter of the set. Retailers embed structured product data
for Google, which means a machine-readable description of the catalogue is
sitting in the HTML of sites that publish no API at all — including bespoke
stacks and heavily customised platforms.

The shape varies more than the spec suggests, so this handles all of it:
a bare object, a list, an `@graph` wrapper, `offers` as object or list, and
`AggregateOffer` with `lowPrice`/`highPrice` instead of `price`.
"""

from __future__ import annotations

import json
from datetime import date
from html.parser import HTMLParser

from .. import normalize
from ..model import Product, Source, Variant
from . import register


class _ScriptCollector(HTMLParser):
    """Pull the contents of every ld+json script block."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._capture = False
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "script":
            return
        kinds = {k.lower(): (v or "").lower() for k, v in attrs}
        if "ld+json" in kinds.get("type", ""):
            self._capture = True
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._capture:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._capture:
            self.blocks.append("".join(self._buf))
            self._capture = False
            self._buf = []


def _walk(node: object) -> list[dict]:
    """Every dict in the tree that declares itself a Product."""
    found: list[dict] = []
    if isinstance(node, list):
        for child in node:
            found.extend(_walk(child))
    elif isinstance(node, dict):
        types = node.get("@type", "")
        types = [types] if isinstance(types, str) else list(types or [])
        if any(str(t).lower() == "product" for t in types):
            found.append(node)
        for key in ("@graph", "itemListElement", "hasVariant", "item"):
            if key in node:
                found.extend(_walk(node[key]))
    return found


def _offer_prices(offers: object) -> tuple[list, list, bool]:
    """Return (prices, compare_prices, any_in_stock) from any offers shape."""
    prices, compares, in_stock = [], [], False
    items = offers if isinstance(offers, list) else [offers]
    for offer in items:
        if not isinstance(offer, dict):
            continue
        for field in ("price", "lowPrice"):
            p = normalize.price(offer.get(field))
            if p is not None:
                prices.append(p)
                break
        high = normalize.price(offer.get("highPrice"))
        if high is not None:
            compares.append(high)
        availability = str(offer.get("availability", "")).lower()
        if not availability or "instock" in availability.replace("_", ""):
            in_stock = True
        for nested in ("offers",):
            if nested in offer:
                p2, c2, s2 = _offer_prices(offer[nested])
                prices.extend(p2)
                compares.extend(c2)
                in_stock = in_stock or s2
    return prices, compares, in_stock


@register("jsonld")
def parse(payload: str | bytes, source: Source) -> list[Product]:
    text = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else payload
    collector = _ScriptCollector()
    collector.feed(text)

    out: list[Product] = []
    seen_handles: set[str] = set()

    for block in collector.blocks:
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue  # a broken block must not kill the page

        for node in _walk(data):
            url = str(node.get("url") or node.get("@id") or "")
            handle = url.rstrip("/").rsplit("/", 1)[-1] if url else ""
            handle = handle or str(node.get("sku") or node.get("name", ""))[:80]
            if not handle or handle in seen_handles:
                continue
            seen_handles.add(handle)

            prices, compares, in_stock = _offer_prices(node.get("offers"))
            title = str(node.get("name", ""))
            desc = str(node.get("description", ""))
            brand = node.get("brand")
            if isinstance(brand, dict):
                brand = brand.get("name")

            images = node.get("image") or []
            images = [images] if isinstance(images, str) else [
                i if isinstance(i, str) else i.get("url", "")
                for i in images
            ]

            out.append(Product(
                brand=source.brand,
                handle=handle,
                title=title,
                url=url or source.url,
                price=min(prices) if prices else None,
                compare_at=max(compares) if compares and max(compares) not in prices
                else None,
                currency=source.currency,
                colour=normalize.colour(str(node.get("color") or ""), title, desc),
                material=normalize.material(str(node.get("material") or ""),
                                            title, desc),
                images=[i for i in images if i],
                variants=[Variant(sku=str(node.get("sku") or handle),
                                  in_stock=in_stock)],
                available=in_stock,
                seen=date.today(),
            ))
    return out
