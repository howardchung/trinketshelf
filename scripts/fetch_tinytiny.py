#!/usr/bin/env python3
"""Sync POP MART Tinytiny catalog (`public/data/tinytiny.json`) & studio photos.

Discovers newly released blind-box series from Art Toy Familia, downloads normalized
512x512 WebP photos into `public/images/`, and repairs any missing local images.
"""

from __future__ import annotations

import argparse

from common import sync_popmart_shelf


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync POP MART Tinytiny catalog & photos.")
    parser.add_argument("--refresh-images", action="store_true", help="Re-download existing local WebPs.")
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


if __name__ == "__main__":
    main()
