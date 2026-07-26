"""shelfscan — read any storefront's public catalogue into one comparable shape."""

from . import adapters, analyse, classify, normalize
from .fetch import FixtureFetcher, HttpFetcher
from .model import Product, Source, Variant
from .pipeline import load_sources, scrape, scrape_all
from .store import Store

__version__ = "0.1.0"

__all__ = [
    "adapters", "analyse", "classify", "normalize",
    "FixtureFetcher", "HttpFetcher",
    "Product", "Source", "Variant",
    "load_sources", "scrape", "scrape_all",
    "Store", "__version__",
]
