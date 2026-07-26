"""Storefront adapters.

Each adapter answers one question: given the bytes this storefront served, what
products are on the page? Adapters are *pure* — they take a payload and a
`Source`, and return `Product` objects. They never make requests.

That split is the whole reason this codebase is testable. Fetching is somebody
else's job (`fetch.py`), so every parser can be exercised against a recorded
fixture with no network, no rate limits, and no flakiness when a site redesigns.

Adding support for a new stack means writing one `parse` function and
registering it.
"""

from __future__ import annotations

from collections.abc import Callable

from ..model import Product, Source

Parser = Callable[[str | bytes, Source], list[Product]]

_REGISTRY: dict[str, Parser] = {}


def register(name: str) -> Callable[[Parser], Parser]:
    def decorate(fn: Parser) -> Parser:
        _REGISTRY[name] = fn
        return fn
    return decorate


def get(name: str) -> Parser:
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(
            f"unknown adapter {name!r}; available: {', '.join(sorted(_REGISTRY))}"
        ) from None


def available() -> list[str]:
    return sorted(_REGISTRY)


# Importing the modules is what populates the registry.
from . import html_listing, jsonld, shopify, woocommerce  # noqa: E402,F401

__all__ = ["Parser", "register", "get", "available", "Product", "Source"]
