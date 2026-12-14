# TrinketShelf

An offline-first **React + TypeScript + Vite PWA** for tracking collectible figures, plushies, and Pokémon TCG Grand Master sets with live market pricing, wishlist cost-to-complete summaries, and local persistent storage.

## Features

- **8 Collectible Shelves** — each backed by a single `{ collections, items }` JSON catalog in `public/data/`:

| Shelf | Catalog File | Sets | Items |
| :--- | :--- | ---: | ---: |
| **Sonny Angel** | `public/data/sonny-angel.json` | 231 | 1,594 |
| **Smiski** | `public/data/smiski.json` | 31 | 184 |
| **Skullpanda** | `public/data/skullpanda.json` | 33 | 411 |
| **Tinytiny** | `public/data/tinytiny.json` | 5 | 91 |
| **Sylvanian Families** | `public/data/sylvanian-families.json` | 43 | 295 |
| **Zsiga** | `public/data/zsiga.json` | 18 | 201 |
| **Jellycat** | `public/data/jellycat.json` | 9 | 3,765 |
| **Pokémon TCG** | `public/data/pokemon-tcg.json` | 178 | 35,602 |

- **Tracking & Valuation**: Mark items as **Unowned**, **Owned**, **Wishlist**, or **Duplicate** with quantities, notes, acquired dates, custom prices, and custom items. Tracks **Owned Value** and **Cost to Complete** (wishlisted items), distinguishing live market prices from baseline estimates (`est.`).
- **Navigation & Filtering**: Shelf overview cards, chronological descending set ordering (`releaseDate`), sub-category tabs (e.g. Sonny Angel Regular / Hippers / Limited / Vintage / Unrefined / Artist / Special; Pokémon eras), rarity/status filters, search, and per-view scroll position restoration.
- **Offline-First Persistence & GitHub Sync**: Stores user state (`trinketshelf_store_v1`) in both `localStorage` and the Origin Private File System (OPFS), with automatic/manual backup and one-click restore via GitHub (`howardchung/data` by default, using a user-supplied Personal Access Token), full JSON export/import, and a Service Worker (`public/sw.js`).
- **Provenance Links**: Every item links back to its catalog, image, and pricing sources in the detail modal.

## Codebase Structure

```text
├── public/
│   ├── data/                  # One { collections, items } JSON per shelf + prices.json & prices-estimated.json
│   ├── images/                # Normalized 512×512 WebP photos & SVG fallback portraits
│   ├── icons/                 # PWA app icons
│   ├── manifest.webmanifest   # PWA manifest
│   └── sw.js                  # Cache-versioned Service Worker
├── src/
│   ├── main.tsx               # App bootstrap, catalog preload, Service Worker registration
│   ├── App.tsx                # Main shell, shelf/set routing, filters, chronological sorting, scroll restore
│   ├── types.ts               # Core TypeScript types (CollectionMeta, CatalogItem, PersistedStore)
│   ├── index.css              # Global styling and responsive layout
│   ├── components/
│   │   ├── CollectionOverview.tsx   # Top-level shelf & sub-series overview grid
│   │   ├── PokemonSetsOverview.tsx  # Era-grouped Pokémon TCG set cards
│   │   ├── ItemCard.tsx             # Individual collectible card with status & price badge
│   │   ├── ItemDetailModal.tsx      # Item editor (status, qty, notes, custom price, provenance links)
│   │   ├── AddItemModal.tsx         # Add custom item modal
│   │   └── GitHubSyncModal.tsx      # GitHub token/repo settings, manual backup & restore modal
│   ├── data/
│   │   ├── catalog.ts         # Parallel JSON loader populating COLLECTIONS, DEFAULT_ITEMS & shelf lists
│   │   ├── pokemonSets.ts     # Pokémon TCG set metadata store & Grand Master totals
│   │   ├── prices.ts          # Price lookup helpers (live, estimated, custom)
│   │   └── sources.ts         # Human-readable source labels & URL resolvers
│   ├── hooks/
│   │   ├── useCollectionStore.ts    # Collection state, mutations, JSON import/export, OPFS sync
│   │   ├── useGitHubSync.ts         # Debounced auto-backup & state restore against GitHub Contents API
│   │   └── usePwaInstall.ts         # PWA install prompt & standalone detection
│   └── utils/
│       ├── githubBackup.ts    # GitHub Contents/Blobs REST API client & UTF-8 base64 helpers
│       └── opfsStorage.ts     # Origin Private File System read/write helpers
├── scripts/                   # Python 3.10+ catalog, image & price sync scripts (see scripts/README.md)
└── .github/workflows/
    └── refresh-and-build.yml  # Weekly Monday catalog/price refresh, SW bump, verification & build CI
```

## Development

```bash
npm install
npm run dev       # Start Vite dev server
npm run lint      # Run Oxlint
npm run build     # Type-check (tsc -b) and build production bundle into dist/
npm run preview   # Preview production build
```

## Data & Pricing Scripts

Each shelf has a single self-contained Python sync script in `scripts/` (requiring Python 3.10+ and `pillow`):

- `scripts/fetch_sonny_angel.py` — Syncs `angelvaulttracker.com` + Toysez/Ri-Son/Art Toy Familia/Gurashies prices into `public/data/sonny-angel.json`.
- `scripts/fetch_smiski.py` — Syncs `smiski.com` official series + Ri-Son/Gurashies/Art Toy Familia secrets, accessories, and prices into `public/data/smiski.json`.
- `scripts/fetch_skullpanda.py`, `scripts/fetch_zsiga.py`, `scripts/fetch_tinytiny.py` — Sync POP MART series, photos, and prices from Art Toy Familia & Toysez.
- `scripts/fetch_jellycat.py` — Upgrades `.svg` placeholders and refreshes prices from authorized Jellycat stockists.
- `scripts/fetch_sylvanian_families.py` — Maintains the 43-set catalog, release years, SVG fallbacks, and Kobee Japan prices.
- `scripts/fetch_pokemon_tcg.py` — Clones `PokemonTCG/pokemon-tcg-data`, merges Simplified Chinese `CSV4C` (PriceCharting), and applies TCGplayer market prices (`tcgcsv.com`) into `public/data/pokemon-tcg.json`.
- `scripts/apply_catalog_overrides.py` — Applies curated manual fixes after refreshes.
- `scripts/verify_catalog.py` — Verifies every local `/images/*` reference exists and is non-empty.

See [scripts/README.md](scripts/README.md) for CLI flags (`--dry-run`, `--skip-prices`, `--refresh-images`, `--prices-only`).
