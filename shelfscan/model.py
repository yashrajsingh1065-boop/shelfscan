"""What a catalogue looks like once the storefront differences are gone.

Every adapter, whatever stack it reads, returns these types. Nothing downstream
knows or cares whether a product came from a Shopify JSON endpoint or was parsed
out of embedded JSON-LD.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class Variant:
    """One buyable permutation: a size, a colour, or both."""

    sku: str
    size: str | None = None
    colour: str | None = None
    price: Decimal | None = None
    in_stock: bool = True


@dataclass(slots=True)
class Product:
    brand: str
    handle: str                     # stable per-brand identifier, from the URL
    title: str
    url: str
    price: Decimal | None = None            # current selling price
    compare_at: Decimal | None = None       # pre-markdown price, when published
    currency: str = "GBP"
    category: str | None = None             # assigned by classify
    colour: str | None = None               # normalised
    material: str | None = None             # normalised
    images: list[str] = field(default_factory=list)
    variants: list[Variant] = field(default_factory=list)
    available: bool = True
    seen: date | None = None
    raw_tags: list[str] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str]:
        return (self.brand, self.handle)

    @property
    def discount(self) -> float | None:
        """Markdown depth, if the storefront publishes a compare-at price."""
        if not self.compare_at or not self.price or self.compare_at <= 0:
            return None
        if self.compare_at <= self.price:
            return None
        return float(1 - (self.price / self.compare_at))

    def sizes(self) -> list[str]:
        return sorted({v.size for v in self.variants if v.size})

    def size_availability(self) -> float | None:
        """Share of published sizes actually in stock.

        This is the single most useful number a catalogue gives you and almost
        nobody records it: it is how you tell a bestseller mid-sell-through from
        a product that was never bought deep in the first place.
        """
        sized = [v for v in self.variants if v.size]
        if not sized:
            return None
        return sum(v.in_stock for v in sized) / len(sized)


@dataclass(frozen=True, slots=True)
class Source:
    """A storefront to read, and how to read it."""

    brand: str
    url: str
    adapter: str
    currency: str = "GBP"
    # adapter-specific settings, e.g. collection handles or a listing selector
    options: dict[str, object] = field(default_factory=dict)
    rate_limit: float = 1.0        # seconds between requests
    enabled: bool = True
