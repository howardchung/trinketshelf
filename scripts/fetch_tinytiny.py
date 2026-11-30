#!/usr/bin/env python3
"""Sync POP MART Tinytiny catalog (`public/data/tinytiny.json`), photos & prices."""

from __future__ import annotations

import argparse

from common import (
    fetch_atf_tinytiny_prices,
    fetch_store_prices,
    refresh_shelf_prices,
    sync_popmart_shelf,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync POP MART Tinytiny catalog, photos & prices.")
    parser.add_argument("--refresh-images", action="store_true", help="Re-download existing local WebPs.")
    parser.add_argument("--skip-prices", action="store_true", help="Skip refreshing live market prices.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    args = parser.parse_args()

    sync_popmart_shelf(
        shelf_slug="tinytiny",
        json_name="tinytiny.json",
        id_prefix="tinytiny-series",
        shelf_label="Tinytiny",
        accent="#4F94A8",
        accent_soft="#EAF5F8",
        accent_text="#2A6070",
        emoji="🔑",
        refresh_images=args.refresh_images,
        dry_run=args.dry_run,
    )

    if not args.skip_prices:
        pool = (
            fetch_atf_tinytiny_prices()
            + fetch_store_prices("https://toysez.com/collections/tinytiny/products.json?limit=250&page={}", 3)
        )
        refresh_shelf_prices("tinytiny.json", pool, fill_popmart_dates=True, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
