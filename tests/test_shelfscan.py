"""Adapter, normaliser and store tests.

Every adapter test runs against a recorded fixture through `FixtureFetcher`, so
the suite needs no network. That is the point of keeping parsers pure: a site
redesign cannot turn the test suite red, and a parser bug cannot hide behind a
timeout.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from shelfscan import FixtureFetcher, Source, Store, adapters, analyse, classify, normalize
from shelfscan.model import Product, Variant
from shelfscan.pipeline import scrape

FIXTURES = Path(__file__).parent / "fixtures"


def read(name: str) -> str:
    return (FIXTURES / name).read_text()


# --------------------------------------------------------------------------
# shopify
# --------------------------------------------------------------------------

SHOPIFY = Source("Northgate", "https://northgate.example", "shopify")


def test_shopify_parses_all_products():
    products = adapters.get("shopify")(read("shopify_products.json"), SHOPIFY)
    assert len(products) == 5
    assert {p.handle for p in products} >= {"halden-wool-blazer-navy",
                                            "ashcombe-oxford-shirt"}


def test_shopify_reads_storefront_price_as_decimal_not_minor_units():
    """The storefront JSON publishes decimal strings. Reading them as minor
    units inflates every price by 100 and still looks plausible."""
    products = adapters.get("shopify")(read("shopify_products.json"), SHOPIFY)
    blazer = next(p for p in products if p.handle == "halden-wool-blazer-navy")
    assert blazer.price == Decimal("289.00")
    assert blazer.compare_at == Decimal("365.00")
    assert blazer.discount == pytest.approx(0.2082, abs=1e-3)


def test_shopify_recovers_size_and_colour_from_unnamed_options():
    products = adapters.get("shopify")(read("shopify_products.json"), SHOPIFY)
    blazer = next(p for p in products if p.handle == "halden-wool-blazer-navy")
    assert blazer.sizes() == ["38", "40", "42", "44"]
    assert blazer.colour == "navy"


def test_shopify_size_availability():
    """Two of four sizes in stock."""
    products = adapters.get("shopify")(read("shopify_products.json"), SHOPIFY)
    blazer = next(p for p in products if p.handle == "halden-wool-blazer-navy")
    assert blazer.size_availability() == 0.5


def test_shopify_uk_sizes_normalised():
    products = adapters.get("shopify")(read("shopify_products.json"), SHOPIFY)
    derby = next(p for p in products if p.handle == "marrick-leather-derby")
    assert derby.sizes() == ["10", "7", "8", "9"]  # string sort
    assert derby.size_availability() == 0.25


# --------------------------------------------------------------------------
# woocommerce
# --------------------------------------------------------------------------

WOO = Source("Ferrers", "https://ferrers.example", "woocommerce")


def test_woocommerce_divides_minor_units():
    """24500 with currency_minor_unit 2 is £245.00, not £24,500."""
    products = adapters.get("woocommerce")(read("woocommerce_products.json"), WOO)
    jacket = next(p for p in products if p.handle == "ravensworth-linen-jacket")
    assert jacket.price == Decimal("245.00")
    assert jacket.compare_at == Decimal("310.00")


def test_woocommerce_no_false_markdown_when_regular_equals_price():
    products = adapters.get("woocommerce")(read("woocommerce_products.json"), WOO)
    jumper = next(p for p in products if p.handle == "wetherby-merino-jumper")
    assert jumper.compare_at is None
    assert jumper.discount is None


def test_woocommerce_reads_both_colour_and_color_spellings():
    products = adapters.get("woocommerce")(read("woocommerce_products.json"), WOO)
    jumper = next(p for p in products if p.handle == "wetherby-merino-jumper")
    assert jumper.colour == "green"


def test_woocommerce_out_of_stock_flag():
    products = adapters.get("woocommerce")(read("woocommerce_products.json"), WOO)
    chino = next(p for p in products if p.handle == "baxby-cotton-chino")
    assert chino.available is False


# --------------------------------------------------------------------------
# json-ld
# --------------------------------------------------------------------------

JSONLD = Source("Aldworth", "https://aldworth.example", "jsonld")


def test_jsonld_reads_graph_and_survives_a_malformed_block():
    """The fixture contains one deliberately broken script block between two
    valid ones. A parse error there must not lose the page."""
    products = adapters.get("jsonld")(read("jsonld_page.html"), JSONLD)
    handles = {p.handle for p in products}
    assert handles == {"strathaven-wool-overcoat", "kelmarsh-quilted-gilet",
                       "penhale-waxed-jacket"}


def test_jsonld_handles_aggregate_offer():
    products = adapters.get("jsonld")(read("jsonld_page.html"), JSONLD)
    gilet = next(p for p in products if p.handle == "kelmarsh-quilted-gilet")
    assert gilet.price == Decimal("165.00")


def test_jsonld_reads_availability():
    products = adapters.get("jsonld")(read("jsonld_page.html"), JSONLD)
    penhale = next(p for p in products if p.handle == "penhale-waxed-jacket")
    assert penhale.available is False


# --------------------------------------------------------------------------
# html listing
# --------------------------------------------------------------------------

LISTING = Source("Pellam", "https://pellam.example", "html_listing",
                 options={"card_class": "product-card", "price_class": "price"})


def test_html_listing_recovers_every_card_despite_malformed_markup():
    """Card three has an unclosed <a>. A depth counter alone would let it
    swallow card four; a new card starting is treated as an implicit close."""
    products = adapters.get("html_listing")(read("listing_page.html"), LISTING)
    assert len(products) == 4
    assert {p.handle for p in products} == {
        "thurlow-pebble-belt", "eastcote-silk-pocket-square",
        "langton-merino-socks", "redmile-leather-wallet"}


def test_html_listing_reads_was_price_as_compare_at():
    products = adapters.get("html_listing")(read("listing_page.html"), LISTING)
    square = next(p for p in products if p.handle == "eastcote-silk-pocket-square")
    assert square.price == Decimal("38.00")
    assert square.compare_at == Decimal("55.00")


def test_html_listing_resolves_relative_urls():
    products = adapters.get("html_listing")(read("listing_page.html"), LISTING)
    belt = next(p for p in products if p.handle == "thurlow-pebble-belt")
    assert belt.url.startswith("https://pellam.example/")


# --------------------------------------------------------------------------
# normalisers
# --------------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("Midnight Navy", "navy"), ("Dark Blue", "blue"), ("Optic White", "white"),
    ("Off White", "off-white"), ("Charcoal", "grey"), ("Cognac", "brown"),
    ("Forest Green", "green"), ("Burgundy", "red"), ("Éclat Crème", "cream"),
    ("NVY/001", None), ("", None), ("zzz", None),
])
def test_colour_normalisation(raw, expected):
    assert normalize.colour(raw) == expected


def test_colour_specific_beats_generic():
    """'off white' must not be swallowed by 'white'."""
    assert normalize.colour("Off White Linen") == "off-white"


@pytest.mark.parametrize("raw,expected", [
    ("100% Merino Wool", "wool"), ("Irish Linen", "linen"),
    ("Calfskin Leather", "leather"), ("Cotton Twill", "cotton"),
    ("Polyester blend", "synthetic"), ("unobtainium", None),
])
def test_material_normalisation(raw, expected):
    assert normalize.material(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("UK 8", "8"), ("08", "8"), ("size 10", "10"), ("10.5", "10.5"),
    ("Medium", "M"), ("xl", "XL"), ("One Size", "OS"), (None, None),
])
def test_size_normalisation(raw, expected):
    assert normalize.size(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("£129.00", Decimal("129.00")), ("1,299.00", Decimal("1299.00")),
    ("1.299,00", Decimal("1299.00")), ("245", Decimal("245")),
    (99.5, Decimal("99.5")), ("", None), (None, None), ("free", None),
])
def test_price_parsing(raw, expected):
    assert normalize.price(raw) == expected


# --------------------------------------------------------------------------
# classification
# --------------------------------------------------------------------------

@pytest.mark.parametrize("title,expected", [
    ("Halden Wool Blazer", "blazer"),
    ("Strathaven Wool Overcoat", "overcoat"),
    ("Tolland Silk Tie", "tie"),
    ("Eastcote Silk Pocket Square", "pocket-square"),
    ("Marrick Leather Derby", "shoe"),
    ("Baxby Cotton Chino", "trouser"),
    ("Wetherby Merino Jumper", "knitwear"),
    ("Thurlow Pebble-Grain Belt", "belt"),
    ("Langton Merino Socks", "sock"),
    ("Something Unrecognisable", None),
])
def test_category_rules(title, expected):
    assert classify.category(title) == expected


def test_merchandising_noise_stripped():
    """'The Wedding Suit Edit' is still a suit; 'Sale' is not a category."""
    assert classify.category("The Wedding Suit Edit") == "suit"
    assert classify.category("New In Sale Tie") == "tie"


def test_specific_rule_beats_generic():
    assert classify.category("Black Tie Dinner Jacket") == "suit" or \
        classify.category("Midnight Dinner Jacket") == "dinner-jacket"
    assert classify.category("Polo Shirt") == "polo"


# --------------------------------------------------------------------------
# pipeline and store
# --------------------------------------------------------------------------

def test_pipeline_end_to_end_offline():
    fetcher = FixtureFetcher({
        "https://northgate.example/products.json?limit=250&page=1":
            FIXTURES / "shopify_products.json",
    })
    products = scrape(SHOPIFY, fetcher, pages=1)
    assert len(products) == 5
    assert classify.coverage(products) == 1.0


def test_pipeline_stops_on_empty_page():
    fetcher = FixtureFetcher({
        "https://northgate.example/products.json?limit=250&page=1":
            FIXTURES / "shopify_products.json",
    })
    scrape(SHOPIFY, fetcher, pages=10)
    # page 2 returns nothing, so pagination must stop rather than walk all 10
    assert len(fetcher.calls) == 2


def test_store_upsert_is_idempotent(tmp_path):
    products = adapters.get("shopify")(read("shopify_products.json"), SHOPIFY)
    db = tmp_path / "t.db"
    with Store(db) as store:
        store.upsert(products)
        store.upsert(products)
        assert store.count() == 5
        # unchanged prices must not append duplicate history rows
        hist = store.history("Northgate", "halden-wool-blazer-navy")
        assert len(hist) == 1


def test_store_records_price_change(tmp_path):
    from datetime import date, timedelta
    products = adapters.get("shopify")(read("shopify_products.json"), SHOPIFY)
    db = tmp_path / "t.db"
    with Store(db) as store:
        store.upsert(products, observed=date(2026, 3, 1))
        blazer = next(p for p in products if p.handle == "halden-wool-blazer-navy")
        blazer.price = Decimal("199.00")
        store.upsert(products, observed=date(2026, 3, 1) + timedelta(days=7))

        hist = store.history("Northgate", "halden-wool-blazer-navy")
        assert len(hist) == 2
        events = store.markdown_events()
        assert any(e["handle"] == "halden-wool-blazer-navy" for e in events)


# --------------------------------------------------------------------------
# analysis
# --------------------------------------------------------------------------

def _p(price, **kw):
    return Product(brand="B", handle=str(price), title="t", url="u",
                   price=Decimal(str(price)), **kw)


def test_price_ladder_bands_sum_to_all_products():
    products = [_p(x) for x in (10, 20, 30, 40, 50, 60, 100)]
    bands = analyse.price_ladder(products, bands=5)
    assert sum(b.count for b in bands) == len(products)
    assert sum(b.share for b in bands) == pytest.approx(1.0)


def test_price_ladder_empty_input():
    assert analyse.price_ladder([]) == []


def test_markdown_summary():
    products = [
        _p(80, compare_at=Decimal("100")),
        _p(50, compare_at=Decimal("100")),
        _p(100),
    ]
    summary = analyse.markdown(products)
    assert summary.on_markdown == 2
    assert summary.total == 3
    assert summary.mean_depth == pytest.approx(0.35)
    assert summary.deepest == pytest.approx(0.5)


def test_size_gaps_flags_broken_runs():
    thin = Product(brand="B", handle="thin", title="t", url="u", variants=[
        Variant("a", size="38", in_stock=False),
        Variant("b", size="40", in_stock=False),
        Variant("c", size="42", in_stock=True),
    ])
    full = Product(brand="B", handle="full", title="t", url="u", variants=[
        Variant("d", size="38", in_stock=True),
        Variant("e", size="40", in_stock=True),
    ])
    gaps = analyse.size_gaps([thin, full])
    assert [p.handle for p in gaps] == ["thin"]


def test_adapters_registry_lists_all_four():
    assert set(adapters.available()) == {
        "shopify", "woocommerce", "jsonld", "html_listing"}


def test_unknown_adapter_raises_with_suggestions():
    with pytest.raises(KeyError, match="shopify"):
        adapters.get("magento")
