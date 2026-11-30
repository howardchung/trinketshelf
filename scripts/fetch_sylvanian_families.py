#!/usr/bin/env python3
"""Unified, reproducible Sylvanian Families catalog & image sync for TrinketShelf.

Maintains the authoritative 43-set Sylvanian Families catalog
(`public/data/sylvanian-families.json`, 43 series / 295 figures):
  - Main Series (sf-01 .. sf-16 + sf-16b Baby Magical Wizard Friends)
  - Kuji Lottery Japan Only (sf-17 .. sf-21)
  - JP Store Lotteries (sf-22 .. sf-25)
  - Official Store 6-Figure Bags / Doki Doki Collection (sf-26 .. sf-31)
  - Boxes (sf-32 .. sf-35)
  - Calico Critters (sf-36 .. sf-39)
  - Others / Newborns (sf-40 .. sf-42)

Idempotent & safe:
  - Preserves all existing item IDs, WebP photos, and curated rosters.
  - Enforces authoritative release dates (`SYLVANIAN_YEARS`) and canonical `sourceUrl`s.
  - Repairs any missing local `.webp` (from `imageSourceUrl`) or `.svg` portraits.
  - Optionally (`--upgrade-svgs`) queries Kobee Japan (`store.kobeejapan.net`) to
    upgrade `.svg` placeholders to real WebP photos on strict token matches.

Usage:
  python3 scripts/fetch_sylvanian_families.py                 # Verify & sync metadata/images
  python3 scripts/fetch_sylvanian_families.py --upgrade-svgs  # Also upgrade SVG placeholders via Kobee Japan
  python3 scripts/fetch_sylvanian_families.py --refresh-images # Re-download local WebPs
  python3 scripts/fetch_sylvanian_families.py --dry-run       # Preview without writing
"""

from __future__ import annotations

import argparse
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from common import (
    IMAGES_DIR,
    PROJECT_ROOT,
    download_and_normalize_image,
    fetch_json,
    fetch_store_prices,
    refresh_shelf_prices,
)

SF_JSON = PROJECT_ROOT / "public" / "data" / "sylvanian-families.json"
KOBEE_BASE = "https://store.kobeejapan.net/collections/blind-bag/products.json?limit=250&page={}"

SYLVANIAN_YEARS: dict[str, str] = {
    "sf-01-baby-band": "2018",
    "sf-02-baby-shopping": "2019",
    "sf-03-baby-outdoor": "2019",
    "sf-04-baby-party": "2019",
    "sf-05-baby-camping": "2020",
    "sf-06-baby-costume": "2020",
    "sf-07-magical-baby": "2021",
    "sf-08-baby-treats": "2021",
    "sf-09-baby-fun-hair": "2022",
    "sf-10-baby-fairytale": "2022",
    "sf-11-baby-seashore-friends": "2023",
    "sf-12-baby-forest-costume": "2023",
    "sf-13-baking-baby-party": "2024",
    "sf-14-blooming-baby-friends": "2024",
    "sf-15-baby-builder": "2025",
    "sf-16-baby-woodland-fairy": "2025",
    "sf-16b-baby-magical-wizard-friends": "2026",
    "sf-17-kuji-2021-shopping": "2021",
    "sf-18-kuji-2022-undersea": "2022",
    "sf-19-kuji-2023-forest": "2023",
    "sf-20-kuji-2024-delicious-parade": "2024",
    "sf-21-kuji-2025-happy-sweets": "2025",
    "sf-22-40th-anniversary-rabbits": "2025",
    "sf-23-pushchairs": "2025",
    "sf-24-flower-beds": "2025",
    "sf-25-flower-sofas": "2025",
    "sf-26-aqua-parade": "2022",
    "sf-27-fruits-1": "2023",
    "sf-28-fruits-2": "2023",
    "sf-29-ocean-babies": "2024",
    "sf-30-milky-way": "2025",
    "sf-31-tea-party": "2025",
    "sf-32-seaside-friends-children": "2024",
    "sf-33-milky-way-children": "2025",
    "sf-34-tea-party-children": "2025",
    "sf-35-mermaid-baby-furniture": "2023",
    "sf-36-fruits-3": "2025",
    "sf-37-fruits-4": "2025",
    "sf-38-very-berry-babies": "2023",
    "sf-39-bistro-babies": "2025",
    "sf-40-mini-party-babies": "2025",
    "sf-41-mini-fairytale-babies": "2025",
    "sf-42-6-figure-baby-shopping": "2023",
}

SKIP_PACK_PATTERNS = (
    "[used]",
    "one blind bag",
    "one blind box",
    "blind box contains",
    "complete set",
    "full set",
    "all 8",
    "all 6",
    "all 9",
    "set of ",
    "box of ",
    "assorted",
    "sealed",
    "random",
)

STOP_TOKS = {
    "sylvanian", "families", "calico", "critters", "series", "baby", "babies",
    "blind", "bag", "box", "with", "the", "and", "of", "in", "mini", "figure",
}


def norm_toks(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - STOP_TOKS


def wrap_lines(text: str, max_chars: int = 19) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= max_chars:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines[:4]


def make_svg(
    name: str,
    short_name: str,
    accent: str,
    accent_soft: str,
    accent_text: str,
    emoji: str,
) -> str:
    lines = wrap_lines(name, 19)
    start_y = 248 - (len(lines) - 1) * 14
    tspans = "".join(
        f'<text x="200" y="{start_y + i * 30}" text-anchor="middle" '
        f'font-family="system-ui,-apple-system,sans-serif" font-size="22" font-weight="700" '
        f'fill="{accent_text}">{html.escape(line)}</text>'
        for i, line in enumerate(lines)
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 400" width="400" height="400">'
        f'<rect width="400" height="400" rx="36" fill="{accent_soft}"/>'
        f'<circle cx="200" cy="138" r="56" fill="#FFFFFF" stroke="{accent}" stroke-width="5"/>'
        f'<text x="200" y="156" text-anchor="middle" font-size="48">{html.escape(emoji)}</text>'
        f"{tspans}"
        f'<rect x="60" y="324" width="280" height="36" rx="18" fill="{accent}" opacity="0.16"/>'
        f'<text x="200" y="347" text-anchor="middle" font-family="system-ui,-apple-system,sans-serif" '
        f'font-size="13" font-weight="600" fill="{accent_text}">{html.escape(short_name[:34])}</text>'
        "</svg>"
    )


def fetch_kobee_products(max_pages: int = 6) -> list[dict]:
    products: list[dict] = []
    for page in range(1, max_pages + 1):
        try:
            batch = fetch_json(KOBEE_BASE.format(page)).get("products", [])
            if not batch:
                break
            products.extend(batch)
            if len(batch) < 250:
                break
        except Exception:
            break
    return products


def main() -> None:
    parser = argparse.ArgumentParser(description="Unified reproducible Sylvanian Families catalog & image sync.")
    parser.add_argument("--upgrade-svgs", action="store_true", help="Upgrade SVG placeholders using live Kobee Japan photos.")
    parser.add_argument("--refresh-images", action="store_true", help="Re-download existing local WebPs from imageSourceUrl.")
    parser.add_argument("--skip-prices", action="store_true", help="Skip refreshing live market prices.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    args = parser.parse_args()

    data = json.loads(SF_JSON.read_text(encoding="utf-8"))
    col_by_id = {c["id"]: c for c in data["collections"]}

    meta_updated = 0
    for c in data["collections"]:
        cid = c["id"]
        if not c.get("releaseDate") and cid in SYLVANIAN_YEARS:
            c["releaseDate"] = SYLVANIAN_YEARS[cid]
            meta_updated += 1

    # Optional: upgrade .svg placeholders using live Kobee Japan individual listings
    upgraded_svgs = 0
    download_tasks: list[tuple[str, str, Path]] = []
    if args.upgrade_svgs:
        prods = fetch_kobee_products()
        print(f"Fetched {len(prods)} Kobee Japan products for SVG upgrade check")
        index: list[tuple[set[str], str, str]] = []
        for p in prods:
            title = (p.get("title") or "").strip()
            tl = title.lower()
            if any(pat in tl for pat in SKIP_PACK_PATTERNS):
                continue
            handle = p.get("handle", "")
            imgs = p.get("images") or []
            if not handle or not imgs or not imgs[0].get("src"):
                continue
            ptoks = norm_toks(title)
            if len(ptoks) >= 2:
                index.append((ptoks, f"https://store.kobeejapan.net/products/{handle}", imgs[0]["src"]))

        for it in data["items"]:
            if not it.get("image", "").endswith(".svg"):
                continue
            it_toks = norm_toks(f"{it['series']} {it['name']}")
            if len(it_toks) < 2:
                continue
            best = None
            best_sc = 0.0
            for ptoks, purl, img in index:
                sc = len(it_toks & ptoks) / len(it_toks)
                if sc > best_sc:
                    best_sc = sc
                    best = (purl, img)
            if best and best_sc >= 0.75:
                purl, img = best
                old_svg = IMAGES_DIR / f"{it['id']}.svg"
                new_webp = IMAGES_DIR / f"{it['id']}.webp"
                download_tasks.append((it["id"], img, new_webp))
                it["image"] = f"/images/{it['id']}.webp"
                it["sourceUrl"] = purl
                it["imageSourceUrl"] = img
                if not args.dry_run and old_svg.exists():
                    old_svg.unlink()
                upgraded_svgs += 1

    # Ensure canonical sourceUrl and repair any missing local images
    repaired_webp = 0
    repaired_svg = 0
    for it in data["items"]:
        img_rel = it["image"]
        img_path = PROJECT_ROOT / "public" / img_rel.lstrip("/")
        if not it.get("sourceUrl"):
            it["sourceUrl"] = (
                "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags"
                if img_rel.endswith(".svg")
                else "https://store.kobeejapan.net/collections/blind-bag"
            )
            meta_updated += 1

        if img_rel.endswith(".webp"):
            src = it.get("imageSourceUrl") or ""
            if (not img_path.is_file() or args.refresh_images) and src.startswith("http"):
                download_tasks.append((it["id"], src, img_path))
                repaired_webp += 1
        elif img_rel.endswith(".svg") and not img_path.is_file():
            col = col_by_id.get(it["collectionId"], {})
            svg = make_svg(
                it["name"],
                col.get("shortName") or it["series"],
                col.get("accent", "#7A9E7E"),
                col.get("accentSoft", "#EEF6EF"),
                col.get("accentText", "#3E6342"),
                col.get("emoji", "🌼"),
            )
            if not args.dry_run:
                img_path.write_text(svg, encoding="utf-8")
            repaired_svg += 1

    if download_tasks and not args.dry_run:
        print(f"Downloading {len(download_tasks)} Sylvanian Families WebP photos...")
        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = {
                pool.submit(download_and_normalize_image, url, out_path, overwrite=True): iid
                for iid, url, out_path in download_tasks
            }
            for fut in as_completed(futs):
                try:
                    fut.result()
                except Exception as exc:
                    print(f"  WARN {futs[fut]}: {exc}")

    if not args.dry_run and (meta_updated or upgraded_svgs):
        SF_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    webps = sum(1 for i in data["items"] if i["image"].endswith(".webp"))
    svgs = sum(1 for i in data["items"] if i["image"].endswith(".svg"))
    print(
        f"Summary: {len(data['collections'])} Sylvanian Families series, {len(data['items'])} figures "
        f"({webps} WebP, {svgs} SVG | meta_updated={meta_updated}, upgraded_svgs={upgraded_svgs}, "
        f"repaired_webp={repaired_webp}, repaired_svg={repaired_svg})"
    )

    if not args.skip_prices:
        pool = fetch_store_prices("https://store.kobeejapan.net/collections/blind-bag/products.json?limit=250&page={}", 3)
        refresh_shelf_prices("sylvanian-families.json", pool, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
