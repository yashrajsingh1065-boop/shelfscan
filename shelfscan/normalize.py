"""Turning storefront prose into comparable values.

Two retailers never describe the same product the same way. One says
"Midnight Navy", another "Dark Blue", a third "NVY/001". Comparing assortments
across brands is mostly this problem, and it is the part that quietly decides
whether the resulting analysis means anything.

The rule here: normalise to a small closed vocabulary, and when nothing matches,
return `None` rather than guessing. An honest gap is analysable; a wrong colour
silently poisons every aggregate built on top of it.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

# --- colour ---------------------------------------------------------------

# Ordered: longer, more specific phrases first, so "off white" wins over "white"
# and "navy" is not swallowed by a bare "blue" match.
_COLOUR_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("off-white", ("off white", "offwhite", "ecru", "oatmeal", "bone")),
    # "creme" is what accent-folding leaves of "crème", which is a colour name
    # retailers genuinely use. Folding first and matching second means the rule
    # table has to spell the folded form.
    ("cream", ("cream", "creme", "ivory", "vanilla", "champagne")),
    ("white", ("white", "optic", "chalk")),
    ("black", ("black", "jet", "onyx", "noir")),
    ("navy", ("navy", "midnight", "ink", "indigo")),
    ("blue", ("blue", "cobalt", "azure", "denim", "sky", "teal", "aqua")),
    ("grey", ("grey", "gray", "charcoal", "graphite", "slate", "ash", "silver")),
    ("beige", ("beige", "sand", "stone", "khaki", "taupe", "camel", "biscuit")),
    ("brown", ("brown", "tan", "chocolate", "coffee", "cognac", "walnut", "tobacco")),
    ("green", ("green", "olive", "sage", "forest", "emerald", "moss")),
    ("red", ("red", "burgundy", "wine", "maroon", "crimson", "rust", "brick")),
    ("pink", ("pink", "blush", "rose", "fuchsia", "coral")),
    ("purple", ("purple", "lilac", "lavender", "plum", "aubergine", "violet")),
    ("yellow", ("yellow", "mustard", "gold", "ochre", "lemon")),
    ("orange", ("orange", "apricot", "amber", "terracotta")),
    ("multi", ("multi", "print", "floral", "check", "stripe", "pattern")),
]

_MATERIAL_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("cashmere", ("cashmere",)),
    ("silk", ("silk", "mulberry")),
    ("linen", ("linen", "flax")),
    ("wool", ("wool", "merino", "lambswool", "tweed", "flannel")),
    ("leather", ("leather", "suede", "nubuck", "calfskin")),
    ("denim", ("denim",)),
    ("cotton", ("cotton", "poplin", "twill", "oxford", "jersey", "chino")),
    ("viscose", ("viscose", "rayon", "modal", "lyocell", "tencel")),
    ("synthetic", ("polyester", "nylon", "acrylic", "elastane", "spandex",
                   "polyamide")),
]


def _fold(text: str) -> str:
    """Lowercase, strip accents, collapse punctuation to single spaces."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _match(text: str, rules: list[tuple[str, tuple[str, ...]]]) -> str | None:
    folded = f" {_fold(text)} "
    for canonical, needles in rules:
        for needle in needles:
            if f" {needle} " in folded or folded.strip() == needle:
                return canonical
    return None


def colour(*candidates: str | None) -> str | None:
    """First recognisable colour across the candidate strings, else None."""
    for text in candidates:
        if not text:
            continue
        hit = _match(text, _COLOUR_RULES)
        if hit:
            return hit
    return None


def material(*candidates: str | None) -> str | None:
    for text in candidates:
        if not text:
            continue
        hit = _match(text, _MATERIAL_RULES)
        if hit:
            return hit
    return None


# --- size -----------------------------------------------------------------

_ALPHA = {
    "xxs": "XXS", "xs": "XS", "s": "S", "small": "S",
    "m": "M", "medium": "M", "l": "L", "large": "L",
    "xl": "XL", "xxl": "XXL", "2xl": "XXL", "xxxl": "XXXL", "3xl": "XXXL",
    "one size": "OS", "onesize": "OS", "os": "OS", "free": "OS",
}


def size(raw: str | None) -> str | None:
    """Canonical size label.

    Numeric sizes are returned as digits so "8", "08" and "UK 8" collapse to
    one value; alpha sizes map to a fixed ladder. Anything unrecognised comes
    back unchanged rather than being dropped, because an odd size label is
    still a real, countable variant.
    """
    if raw is None:
        return None
    folded = _fold(raw)
    if not folded:
        return None
    if folded in _ALPHA:
        return _ALPHA[folded]

    # Match the numeric part against the *raw* text, not the folded one.
    # Folding collapses punctuation to spaces, which turns "10.5" into "10 5"
    # and silently rounds every half size down to the size below.
    m = re.search(r"(\d{1,3})(?:[.,](\d))?", raw.strip().lower())
    if m:
        whole, frac = int(m.group(1)), m.group(2)
        return f"{whole}.{frac}" if frac and frac != "0" else str(whole)

    return _ALPHA.get(folded.replace(" ", ""), raw.strip())


# --- price ----------------------------------------------------------------

def price(raw: object) -> Decimal | None:
    """Parse a price from whatever the storefront emitted.

    Handles "£129.00", "1,299.00", "12900" (minor units, flagged by the caller),
    floats, and the empty strings that JSON feeds are full of.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float, Decimal)):
        try:
            return Decimal(str(raw))
        except InvalidOperation:
            return None
    text = str(raw).strip()
    if not text:
        return None
    text = re.sub(r"[^\d.,-]", "", text)
    if not text:
        return None
    # 1.299,00 (European) vs 1,299.00 (UK/US)
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        # comma is a decimal separator only with exactly two trailing digits
        text = (text.replace(",", ".") if re.search(r",\d{2}$", text)
                else text.replace(",", ""))
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def minor_units(raw: object, divisor: int = 100) -> Decimal | None:
    """Some APIs publish integer minor units (pence, cents)."""
    value = price(raw)
    return None if value is None else value / divisor
