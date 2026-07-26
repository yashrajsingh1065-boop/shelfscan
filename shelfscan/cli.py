"""Command line: `python -m shelfscan <command>`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import adapters, analyse, classify
from .fetch import FixtureFetcher, HttpFetcher
from .model import Source
from .pipeline import load_sources, scrape_all
from .store import Store

FIXTURES = Path(__file__).parent.parent / "tests" / "fixtures"


def _report(products: list, currency: str = "£") -> None:
    if not products:
        print("no products")
        return

    print(f"\n{len(products)} products, "
          f"{classify.coverage(products):.0%} classified\n")

    print("PRICE LADDER")
    for band in analyse.price_ladder(products):
        bar = "#" * round(band.share * 40)
        print(f"  {band.label(currency):>18}  {band.count:>4}  {bar}")

    print("\nASSORTMENT MIX")
    for name, n, share in analyse.mix(products)[:10]:
        print(f"  {name or 'unclassified':<16} {n:>4}  {share:>6.1%}")

    print("\nPALETTE")
    for name, n, share in analyse.palette(products, 8):
        print(f"  {name or 'unknown':<16} {n:>4}  {share:>6.1%}")

    print(f"\nMARKDOWN\n  {analyse.markdown(products)}")

    gaps = analyse.size_gaps(products)
    if gaps:
        print(f"\nBROKEN SIZE RUNS ({len(gaps)} products under 50% availability)")
        for p in gaps[:8]:
            print(f"  {(p.size_availability() or 0):>5.0%}  {p.title[:56]}")

    brands = analyse.compare_brands(products)
    if len(brands) > 1:
        print("\nBY BRAND")
        print(f"  {'brand':<18}{'n':>5}{'median':>10}{'cats':>6}{'md%':>7}")
        for brand, row in brands.items():
            med = row["median_price"]
            print(f"  {brand:<18}{row['products']:>5}"
                  f"{(f'{med:,.0f}' if med else '-'):>10}"
                  f"{row['categories']:>6}{row['markdown_share']:>7.1%}")


def cmd_demo(args: argparse.Namespace) -> int:
    """Run the whole pipeline against bundled fixtures. No network."""
    sources = [
        Source("Northgate", "https://northgate.example", "shopify"),
        Source("Ferrers", "https://ferrers.example", "woocommerce"),
        Source("Aldworth", "https://aldworth.example", "jsonld"),
        Source("Pellam", "https://pellam.example", "html_listing",
               options={"card_class": "product-card", "price_class": "price"}),
    ]
    mapping = {
        "https://northgate.example/products.json?limit=250&page=1":
            FIXTURES / "shopify_products.json",
        "https://ferrers.example/wp-json/wc/store/v1/products?per_page=100&page=1":
            FIXTURES / "woocommerce_products.json",
        "https://aldworth.example": FIXTURES / "jsonld_page.html",
        "https://pellam.example": FIXTURES / "listing_page.html",
    }
    fetcher = FixtureFetcher({k: v for k, v in mapping.items()})
    products = scrape_all(sources, fetcher, pages=1)
    _report(products)
    return 0


def cmd_scrape(args: argparse.Namespace) -> int:
    sources = load_sources(args.sources)
    if args.brand:
        sources = [s for s in sources if s.brand.lower() == args.brand.lower()]
    if not sources:
        print("no matching sources", file=sys.stderr)
        return 1
    fetcher = HttpFetcher(obey_robots=not args.ignore_robots)
    with Store(args.db) as store:
        products = scrape_all(sources, fetcher, store=store, pages=args.pages)
        print(f"stored {len(products)} products in {args.db}")
        _report(products)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from decimal import Decimal

    from .model import Product
    with Store(args.db) as store:
        rows = store.products(brand=args.brand, category=args.category)
        products = [
            Product(brand=r["brand"], handle=r["handle"], title=r["title"] or "",
                    url=r["url"] or "",
                    price=Decimal(r["price"]) if r["price"] else None,
                    compare_at=Decimal(r["compare_at"]) if r["compare_at"] else None,
                    currency=r["currency"] or "GBP", category=r["category"],
                    colour=r["colour"], material=r["material"],
                    available=bool(r["available"]))
            for r in rows
        ]
        _report(products)
        events = store.markdown_events()
        if events:
            print(f"\nRECENT PRICE CUTS ({len(events)})")
            for e in events[:10]:
                print(f"  {e['observed']}  {e['was']:>8} -> {e['now']:<8} "
                      f"{(e['title'] or '')[:44]}")
    return 0


def cmd_adapters(args: argparse.Namespace) -> int:
    for name in adapters.available():
        print(f"  {name}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="shelfscan",
        description="Read any storefront's public catalogue into one shape.")
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("demo", help="run against bundled fixtures, no network")
    d.set_defaults(func=cmd_demo)

    s = sub.add_parser("scrape", help="read the storefronts in a sources file")
    s.add_argument("--sources", default="sources.yaml")
    s.add_argument("--db", default="shelfscan.db")
    s.add_argument("--brand", help="limit to one brand")
    s.add_argument("--pages", type=int, default=20)
    s.add_argument("--ignore-robots", action="store_true",
                   help="not recommended; robots.txt is honoured by default")
    s.set_defaults(func=cmd_scrape)

    r = sub.add_parser("report", help="analyse what is already stored")
    r.add_argument("--db", default="shelfscan.db")
    r.add_argument("--brand")
    r.add_argument("--category")
    r.set_defaults(func=cmd_report)

    a = sub.add_parser("adapters", help="list registered adapters")
    a.set_defaults(func=cmd_adapters)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
