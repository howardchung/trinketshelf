#!/usr/bin/env python3
"""Sync POP MART Zsiga catalog (`public/data/zsiga.json`), photos & prices."""

from __future__ import annotations

import argparse

from common import fetch_store_prices, refresh_shelf_prices, sync_popmart_shelf


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync POP MART Zsiga catalog, photos & prices.")
    parser.add_argument("--refresh-images", action="store_true", help="Re-download existing local WebPs.")
    parser.add_argument("--skip-prices", action="store_true", help="Skip refreshing live market prices.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    args = parser.parse_args()

    sync_popmart_shelf(
        shelf_slug="zsiga",
        json_name="zsiga.json",
        id_prefix="zs-series",
        shelf_label="Zsiga",
        accent="#C97B63",
        accent_soft="#FAF0EC",
        accent_text="#874532",
        emoji="🦊",
        refresh_images=args.refresh_images,
        dry_run=args.dry_run,
    )

    if not args.skip_prices:
        pool = (
            fetch_store_prices("https://arttoyfamilia.com/collections/zsiga/products.json?limit=250&page={}", 2)
            + fetch_store_prices("https://toysez.com/collections/zsiga/products.json?limit=250&page={}", 3)
        )
        refresh_shelf_prices("zsiga.json", pool, fill_popmart_dates=True, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
