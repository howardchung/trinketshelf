#!/usr/bin/env python3
"""Sync POP MART Skullpanda catalog (`public/data/skullpanda.json`) & studio photos.

Discovers newly released blind-box series from Art Toy Familia, downloads normalized
512x512 WebP photos into `public/images/`, and repairs any missing local images.
"""

from __future__ import annotations

import argparse

from common import sync_popmart_shelf


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync POP MART Skullpanda catalog & photos.")
    parser.add_argument("--refresh-images", action="store_true", help="Re-download existing local WebPs.")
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


if __name__ == "__main__":
    main()
