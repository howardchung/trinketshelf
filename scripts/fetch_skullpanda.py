#!/usr/bin/env python3
"""Sync POP MART Skullpanda catalog (`public/data/skullpanda.json`), photos & prices."""

from __future__ import annotations

import argparse

from common import fetch_store_prices, refresh_shelf_prices, sync_popmart_shelf


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync POP MART Skullpanda catalog, photos & prices.")
    parser.add_argument("--refresh-images", action="store_true", help="Re-download existing local WebPs.")
    parser.add_argument("--skip-prices", action="store_true", help="Skip refreshing live market prices.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    args = parser.parse_args()

    sync_popmart_shelf(
        shelf_slug="skullpanda",
        json_name="skullpanda.json",
        id_prefix="sp-series",
        shelf_label="Skullpanda",
        accent="#7C65B8",
        accent_soft="#F1EEFA",
        accent_text="#4D3885",
        emoji="🌙",
        refresh_images=args.refresh_images,
        dry_run=args.dry_run,
    )

    if not args.skip_prices:
        pool = (
            fetch_store_prices("https://arttoyfamilia.com/collections/skullpanda/products.json?limit=250&page={}", 3)
            + fetch_store_prices("https://toysez.com/collections/skullpanda/products.json?limit=250&page={}", 4)
        )
        refresh_shelf_prices("skullpanda.json", pool, fill_popmart_dates=True, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
