# Data Fetching & Verification Scripts

Python utilities used to fetch official product catalogs, download and normalize collectible photos (`512×512` centered `.webp` on white studio canvas), and verify asset integrity.

## Requirements

- Python 3.10+
- Pillow (`pip install pillow`)

## Scripts

- `common.py` — Shared HTTP fetching, Pillow image normalization, POP MART discovery, and live/baseline Shopify pricing helpers (`refresh_shelf_prices`).
- `fetch_sonny_angel.py` — Unified Sonny Angel catalog, image & price sync (`angelvaulttracker.com` + Toysez/Ri-Son/Art Toy Familia/Gurashies → `public/data/sonny-angel.json`).
  ```bash
  python3 scripts/fetch_sonny_angel.py                  # Full sync + prices
  python3 scripts/fetch_sonny_angel.py --dry-run        # Preview without writing
  ```
- `fetch_smiski.py` — Unified, reproducible Smiski catalog, image & price sync (`smiski.com` + Ri-Son/Gurashies/Art Toy Familia → `public/data/smiski.json`).
  ```bash
  python3 scripts/fetch_smiski.py                  # Full sync + prices
  python3 scripts/fetch_smiski.py --dry-run        # Preview without writing
  ```
- `fetch_tinytiny.py` — Syncs `public/data/tinytiny.json`, photos & prices from Art Toy Familia + Toysez.
  ```bash
  python3 scripts/fetch_tinytiny.py
  ```
- `fetch_skullpanda.py` — Syncs `public/data/skullpanda.json`, photos & prices from Art Toy Familia + Toysez.
  ```bash
  python3 scripts/fetch_skullpanda.py
  ```
- `fetch_jellycat.py` — Syncs `public/data/jellycat.json`, `.svg → .webp` upgrades & prices from authorized Jellycat stockists.
  ```bash
  python3 scripts/fetch_jellycat.py
  ```
- `fetch_zsiga.py` — Syncs `public/data/zsiga.json`, photos & prices from Art Toy Familia + Toysez.
  ```bash
  python3 scripts/fetch_zsiga.py
  ```
- `fetch_sylvanian_families.py` — Syncs `public/data/sylvanian-families.json`, release dates, SVG fallback portraits, optional `.svg → .webp` upgrades (`--upgrade-svgs`), and Kobee Japan prices.
  ```bash
  python3 scripts/fetch_sylvanian_families.py
  ```
- `fetch_pokemon_tcg.py` — Unified Pokémon TCG catalog & price fetcher: clones `PokemonTCG/pokemon-tcg-data` (English sets + Grand Master variants), merges Simplified Chinese `Reward Round (CSV4C)` from PriceCharting, applies real TCGplayer Market Prices via `tcgcsv.com`, and writes `public/data/pokemon-tcg.json`.
  ```bash
  python3 scripts/fetch_pokemon_tcg.py               # Full rebuild + prices
  python3 scripts/fetch_pokemon_tcg.py --prices-only # Refresh prices in-place
  ```
- `verify_catalog.py` — Verifies that every local image path referenced in `public/data/*.json` exists in `public/images/` and is non-empty.
  ```bash
  python3 scripts/verify_catalog.py
  ```
