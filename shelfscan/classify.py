"""Assigning a product to a category.

Retailers' own navigation is not a taxonomy — it is merchandising. The same
garment sits under "New In", "Occasion", "The Wedding Edit" and "Sale" on four
sites, and none of those are categories you can count.

Rules are ordered most-specific first and matched against title, tags and URL
together. A product that matches nothing stays `None`: an unclassified row is
visible and fixable, while a wrong one disappears into an aggregate and quietly
shifts every share it touches.
"""

from __future__ import annotations

import re
import unicodedata

from .model import Product

# (category, phrases). Order matters: "dinner jacket" must be tested before
# "jacket", "polo shirt" before "shirt".
RULES: list[tuple[str, tuple[str, ...]]] = [
    ("suit", ("suit", "two piece", "three piece", "2 piece", "3 piece")),
    ("dinner-jacket", ("dinner jacket", "tuxedo", "tux", "smoking jacket")),
    ("blazer", ("blazer", "sport coat", "sports jacket", "sportcoat")),
    ("overcoat", ("overcoat", "topcoat", "trench", "parka", "puffer",
                  "raincoat", "peacoat", "gilet", "bodywarmer")),
    ("jacket", ("jacket", "bomber", "harrington", "anorak", "windbreaker")),
    ("waistcoat", ("waistcoat", "vest")),
    ("knitwear", ("jumper", "sweater", "cardigan", "knit", "pullover",
                  "sweatshirt", "hoodie")),
    ("polo", ("polo",)),
    ("t-shirt", ("t shirt", "tshirt", "tee", "vest top")),
    ("shirt", ("shirt", "oxford", "poplin")),
    ("trouser", ("trouser", "chino", "pant", "slack", "jean", "denim",
                 "short", "jogger")),
    ("tie", ("tie", "bow tie", "cravat", "necktie")),
    ("pocket-square", ("pocket square", "handkerchief")),
    ("belt", ("belt",)),
    ("sock", ("sock",)),
    ("scarf", ("scarf", "muffler", "stole")),
    ("shoe", ("shoe", "oxford shoe", "derby", "loafer", "brogue", "monk",
              "boot", "chelsea", "sneaker", "trainer")),
    ("bag", ("bag", "holdall", "rucksack", "backpack", "briefcase", "wallet")),
]

# Phrases that are merchandising, not category. Stripped before matching so
# "The Wedding Suit Edit" still classifies as a suit and "Sale Tie" as a tie.
_NOISE = ("new in", "sale", "edit", "collection", "exclusive", "online only",
          "bestseller", "limited", "essentials")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9]+", " ", text.lower())
    for phrase in _NOISE:
        text = text.replace(phrase, " ")
    return f" {' '.join(text.split())} "


def category(*texts: str | None) -> str | None:
    blob = _fold(" ".join(t for t in texts if t))
    for cat, phrases in RULES:
        for phrase in phrases:
            if f" {phrase} " in blob:
                return cat
    # plural fallback: "loafers", "ties", "belts"
    for cat, phrases in RULES:
        for phrase in phrases:
            if f" {phrase}s " in blob:
                return cat
    return None


def classify(product: Product) -> Product:
    """Fill in `category` if it is not already set. Returns the same object."""
    if product.category:
        return product
    product.category = category(
        product.title,
        " ".join(product.raw_tags),
        product.url,
    )
    return product


def classify_all(products: list[Product]) -> list[Product]:
    return [classify(p) for p in products]


def coverage(products: list[Product]) -> float:
    """Share classified. Worth printing on every run — a sudden drop is how you
    learn a site changed its titles before the numbers go wrong."""
    if not products:
        return 0.0
    return sum(p.category is not None for p in products) / len(products)
