#!/usr/bin/env python3
"""Sync Jellycat catalog (`public/data/jellycat.json`) & studio photos.

Queries authorized Jellycat stockists to upgrade existing `.svg` placeholders to
real 512x512 WebP photos (and fill missing prices) on exact normalized name matches,
and repairs any missing local WebP files from `imageSourceUrl`.
"""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

from common import (
    IMAGES_DIR,
    PROJECT_ROOT,
    PUBLIC_DATA_DIR,
    download_and_normalize_image,
    fetch_shopify_products,
    slugify,
)

JELLYCAT_JSON = PUBLIC_DATA_DIR / "jellycat.json"
PRICES_JSON = PUBLIC_DATA_DIR / "prices.json"

JELLYCAT_SKIP = (
    "book", "board book", "if i were", "blanket", "soother", "comforter",
    "blankie", "rattle", "musical pull", "chime", "stroller", "bib",
    "booties", "socks", "tote", "bum bag", "crossbody", "backpack",
    "pouch", "gift bag", "notebook", "journal", "decoration", "ornament",
    "handbag", "shoulder bag", "gift box", "dust bag", "card", "sticker",
    "puzzle", "mug", "pacifier", "teether", "crib", "mobile", "robe",
    "slipper", "hat", "costume", "outfit", "playmat", "pillow", "cushion",
    "lamp", "gigantic", "plush toys", "soft toys", "bundle", "set of", "hc",
)

STOCKISTS = [
    ("https://www.babycubby.com/collections/jellycat/products.json?limit=250&page=1", 1.0),
    ("https://pacifierkids.com/collections/jellycat/products.json?limit=250&page=1", 1.0),
    ("https://faoschwarz.com/collections/jellycat/products.json?limit=250&page=1", 1.0),
    ("https://www.activebaby.ca/collections/jellycat/products.json?limit=250&page=1", 0.72),
    ("https://kolkid.ca/collections/jellycat/products.json?limit=250&page=1", 0.72),
]


def jc_key(name: str) -> str:
    s = name.lower().strip()
    s = re.sub(r"^jellycat\s*[-–:|]?\s*", "", s)
    s = re.sub(
        r"\b(small|medium|large|huge|big|tiny|really|gigantic|original|plush|toy|soft|stuffed|animal|\d+\s*(?:in|inch|cm|\"))\b",
        " ",
        s,
    )
    s = re.sub(r"^amuse?ables?\s+", "amuseables ", s)
    return slugify(s)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync Jellycat catalog & upgrade SVG placeholders.")
    parser.add_argument("--refresh-images", action="store_true", help="Re-download existing local WebPs.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    args = parser.parse_args()

    jc = json.loads(JELLYCAT_JSON.read_text(encoding="utf-8"))
    prices: dict[str, float] = json.loads(PRICES_JSON.read_text(encoding="utf-8")) if PRICES_JSON.is_file() else {}

    svg_by_key = {jc_key(it["name"]): it for it in jc["items"] if it["image"].endswith(".svg")}
    tasks: list[tuple[str, str]] = []
    upgraded = 0

    if svg_by_key:
        for url, fx in STOCKISTS:
            for p in fetch_shopify_products(url):
                title = (p.get("title") or "").strip()
                tl = title.lower()
                if any(bad in tl for bad in JELLYCAT_SKIP):
                    continue
                imgs = p.get("images") or []
                if not imgs or not imgs[0].get("src"):
                    continue
                it = svg_by_key.pop(jc_key(title), None)
                if not it:
                    continue
                tasks.append((it["id"], imgs[0]["src"]))
                old_svg = IMAGES_DIR / f"{it['id']}.svg"
                if not args.dry_run and old_svg.exists():
                    old_svg.unlink()
                it["image"] = f"/images/{it['id']}.webp"
                host = url.split("/")[2]
                handle = p.get("handle", "")
                it["sourceUrl"] = f"https://{host}/products/{handle}" if handle else f"https://{host}/collections/jellycat"
                it["imageSourceUrl"] = imgs[0]["src"]
                if p.get("variants") and p["variants"][0].get("price"):
                    it["priceSourceUrl"] = it["sourceUrl"]
                    if it["id"] not in prices:
                        try:
                            pv = float(p["variants"][0]["price"])
                            if pv > 0:
                                prices[it["id"]] = round(pv * fx, 2)
                        except Exception:
                            pass
                upgraded += 1

    repaired = 0
    for it in jc["items"]:
        img_rel = it.get("image", "")
        src = it.get("imageSourceUrl", "")
        if img_rel.startswith("/images/") and img_rel.endswith(".webp") and src.startswith("http"):
            img_path = PROJECT_ROOT / "public" / img_rel.lstrip("/")
            if not img_path.is_file() or args.refresh_images:
                tasks.append((it["id"], src))
                repaired += 1

    if tasks and not args.dry_run:
        print(f"Downloading {len(tasks)} Jellycat photos...")
        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = {
                pool.submit(download_and_normalize_image, url, IMAGES_DIR / f"{iid}.webp", overwrite=True): iid
                for iid, url in tasks
            }
            for fut in as_completed(futs):
                try:
                    fut.result()
                except Exception as exc:
                    print(f"  WARN {futs[fut]}: {exc}")

    if upgraded and not args.dry_run:
        JELLYCAT_JSON.write_text(json.dumps(jc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if PRICES_JSON.is_file():
            PRICES_JSON.write_text(json.dumps(prices, indent=2) + "\n", encoding="utf-8")

    webps = sum(1 for i in jc["items"] if i["image"].endswith(".webp"))
    svgs = sum(1 for i in jc["items"] if i["image"].endswith(".svg"))
    print(
        f"Summary (Jellycat): {len(jc['collections'])} series, {len(jc['items'])} plushies "
        f"({webps} WebP, {svgs} SVG | upgraded_svgs={upgraded}, repaired_imgs={repaired})"
    )


if __name__ == "__main__":
    main()
