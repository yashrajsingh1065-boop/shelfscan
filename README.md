# shelfscan

**Read any storefront's public catalogue into one comparable shape.**

Anyone who needs to know what a market is actually selling — at what price, in
what colours, how deeply discounted — does it by hand. Someone opens twenty
retailer sites, pastes prices into a spreadsheet, and the sheet is stale within
a fortnight.

The tools that automate this exist. They start around $50,000 a year, which
puts them out of reach of exactly the people who most need the information:
independent brands, small buying teams, researchers, anyone studying pricing or
sustainability who cannot expense a licence.

The data is already public. Every storefront publishes its catalogue — that is
the entire point of a storefront. The obstacle is that each one publishes it
differently.

`shelfscan` reads four different storefront stacks into one product model, so
the analysis is written once.

```
$ python -m shelfscan demo          # runs on bundled fixtures, no network

15 products, 100% classified

PRICE LADDER
            £18–£122     8  #####################
           £122–£226     3  ########
           £226–£330     2  #####
           £330–£435     1  ###
           £435–£540     1  ###

ASSORTMENT MIX
  overcoat            2   13.3%
  jacket              2   13.3%
  blazer              1    6.7%
  shirt               1    6.7%
  ...

MARKDOWN
  6/15 discounted (40.0%), average 25.3%, deepest 31.8%

BROKEN SIZE RUNS (1 products under 50% availability)
    25%  Marrick Leather Derby

BY BRAND
  brand                 n    median  cats    md%
  Aldworth              3       295     2  33.3%
  Ferrers               3        99     3  66.7%
  Northgate             5       145     5  40.0%
  Pellam                4        95     4  25.0%
```

## Four ways in

| Adapter | Reads | Notes |
|---|---|---|
| `shopify` | `/products.json` | Open on every Shopify store, no key, full variant data |
| `woocommerce` | `/wp-json/wc/store/v1/products` | The *public* Store API, not the keyed `wc/v3` |
| `jsonld` | Embedded `schema.org/Product` | Works on bespoke stacks that publish no API at all |
| `html_listing` | Configured listing markup | Last resort; declared in config, not code |

Adapters are **pure functions**: payload in, products out. They never make
requests. That one decision is why the entire test suite runs offline against
recorded fixtures — a site redesign cannot turn the tests red, and a parser bug
cannot hide behind a network timeout.

Adding a stack means writing one `parse` function and registering it.

## The traps

Most of the value in a scraper like this is knowing what quietly goes wrong.
Each of these produces output that looks entirely plausible:

- **Minor units.** WooCommerce publishes `"price": "24500"` with
  `currency_minor_unit: 2`. Read as a decimal, that £245 jacket becomes £24,500
  and every aggregate built on it is wrong. Shopify's *storefront* JSON uses
  decimal strings while its Admin API uses integers — same field name, different
  meaning.
- **Shopify pagination caps.** The collection endpoint stops paginating past a
  few hundred products. Only root-level `/products.json` paging returns
  everything, and the truncation is silent.
- **Void elements in HTML.** `<img>` never emits an end tag. Count it as nesting
  and the depth never rebalances, so a product card containing an image never
  closes and the page returns nothing at all.
- **Accent folding vs the rule table.** Fold "Crème" to "creme", then match
  against a table that only spells "cream", and the colour vanishes. Fold
  "10.5" and the decimal point becomes a space, rounding every half size down.
- **Merchandising is not taxonomy.** "New In", "The Wedding Edit" and "Sale" are
  not categories. Strip them before classifying or the counts are meaningless.

Every one of these is a test in [`tests/`](tests/test_shelfscan.py).

## Honest gaps beat confident guesses

Normalisers return `None` when nothing matches. An unclassified row is visible
and fixable; a wrongly classified one disappears into an aggregate and shifts
every share it touches. `classify.coverage()` is printed on every run for the
same reason — a sudden drop tells you a site changed its titles *before* the
numbers start lying to you.

## Reading a catalogue

Beyond price, the useful signal is **size availability** — the share of
published sizes actually in stock. Almost nobody records it, and it is how you
distinguish a line selling through from one that was never bought deep:

```
BROKEN SIZE RUNS (1 products under 50% availability)
    25%  Marrick Leather Derby
```

Read carefully, that is a demand signal, not a fault report. A well-bought line
looks exactly like this three weeks before it sells out.

Price history is recorded at write time, because it cannot be reconstructed
later. Products upsert in place; every observed price change appends to
`price_history`. Re-running a scrape is idempotent for the catalogue and
additive for the timeline — so `markdown_events()` can tell a permanently cheap
product from one discounted this morning, which no single snapshot can.

## Courtesy

Reading a public catalogue is reasonable. Hammering someone's storefront while
doing it is not — and it is also the fastest way to get blocked, so manners and
self-interest agree.

`HttpFetcher` honours `robots.txt` including `Crawl-delay`, enforces a
per-host minimum gap, backs off exponentially with jitter on 429 and 5xx while
respecting `Retry-After`, and sends a real identifying User-Agent. There is an
`--ignore-robots` flag. Please don't.

## Use

```bash
pip install -e .

python -m shelfscan demo                      # offline, bundled fixtures
python -m shelfscan adapters                  # list registered adapters
python -m shelfscan scrape --sources sources.yaml --db shelf.db
python -m shelfscan report --db shelf.db --category blazer
pytest
```

Sources are declared, not coded:

```yaml
sources:
  - brand: Example
    url: https://example.com
    adapter: shopify
    currency: GBP
    rate_limit: 1.5

  - brand: Bespoke
    url: https://bespoke.example/collections/all
    adapter: html_listing
    options:
      card_class: product-tile
      price_class: price
      listing_urls:
        - https://bespoke.example/collections/all?page=1
```

## As a library

```python
from shelfscan import Source, adapters, analyse, classify

source   = Source("Example", "https://example.com", "shopify")
products = adapters.get("shopify")(payload, source)
products = classify.classify_all(products)

for band in analyse.price_ladder(products):
    print(band.label(), band.count, f"{band.share:.0%}")

print(analyse.markdown(products))
print(analyse.compare_brands(products))
```

## Scope

Reads public catalogue pages only — the same data a browser receives. No
accounts, no paywalled endpoints, no personal data, no attempt to defeat bot
protection. If a site says no in `robots.txt`, the answer is no.

## Licence

MIT.
