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
    fetch_store_prices,
    refresh_shelf_prices,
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
    "assorted", "mystery", "gift card", "seasonal original",
)

STOCKISTS = [
    ("https://www.babycubby.com/collections/jellycat/products.json?limit=250&page=1", 1.0),
    ("https://pacifierkids.com/collections/jellycat/products.json?limit=250&page=1", 1.0),
    ("https://faoschwarz.com/collections/jellycat/products.json?limit=250&page=1", 1.0),
    ("https://www.activebaby.ca/collections/jellycat/products.json?limit=250&page=1", 0.72),
    ("https://kolkid.ca/collections/jellycat/products.json?limit=250&page=1", 0.72),
]

COLLECTION_SERIES_LABEL: dict[str, str] = {
    "jc-amuseables": "Amuseables",
    "jc-bashful-bunnies": "Bashful Bunnies",
    "jc-blossom-bunnies": "Blossom Bunnies",
    "jc-bashful-animals": "Bashful Animals",
    "jc-bears": "Bears & Bartholomew",
    "jc-dragons": "Dragons",
    "jc-smudge": "Smudge",
    "jc-bag-charms": "Bag Charms",
    "jc-animals": "Animals & Friends",
}


def clean_jellycat_title(title: str) -> str:
    s = title.strip()
    s = re.sub(r"^Jellycat\s*[-–:|]?\s*", "", s, flags=re.I)
    s = re.sub(r"\s+by\s+Jellycat\s*$", "", s, flags=re.I)
    s = re.sub(r"\bKey\s*Chain\s+Bag\s+Charm\b", "Bag Charm", s, flags=re.I)
    s = re.sub(r"\bKeyring\s+Bag\s+Charm\b", "Bag Charm", s, flags=re.I)
    s = re.sub(r"\s*[-–]\s*\d+(?:\.\d+)?\s*x\s*\d+(?:\.\d+)?\s*(?:in|inch|inches|cm)\b", "", s, flags=re.I)
    s = re.sub(r"\s*\(\s*(?:20\d\d|bashful)\s*\)\s*$", "", s, flags=re.I)
    s = re.sub(
        r"\s+(?:Really\s+Big|Original|Small|Medium|Large|Huge|Big|Tiny|Little)\s*$",
        "",
        s,
        flags=re.I,
    )
    s = re.sub(r"\s+", " ", s).strip(" -–:|")
    return s


def jc_key(name: str) -> str:
    s = clean_jellycat_title(name).lower()
    s = re.sub(
        r"\b(small|medium|large|huge|big|tiny|really|gigantic|original|plush|toy|soft|stuffed|animal|\d+\s*(?:in|inch|cm|\"))\b",
        " ",
        s,
    )
    s = re.sub(r"^amuse?ables?\s+", "amuseables ", s)
    return slugify(s)


def classify_jellycat_collection(name: str) -> str:
    nl = name.lower()
    if "bag charm" in nl or "keychain" in nl or "keyring" in nl:
        return "jc-bag-charms"
    if "amuseable" in nl:
        return "jc-amuseables"
    if "blossom" in nl and "bunny" in nl:
        return "jc-blossom-bunnies"
    if "bashful" in nl and "bunny" in nl:
        return "jc-bashful-bunnies"
    if "bashful" in nl:
        return "jc-bashful-animals"
    if "dragon" in nl:
        return "jc-dragons"
    if "smudge" in nl:
        return "jc-smudge"
    if "bear" in nl or "bartholomew" in nl or "bumbly" in nl:
        return "jc-bears"
    return "jc-animals"


def _is_non_plush_jellycat(tl: str) -> bool:
    if any(bad in tl for bad in JELLYCAT_SKIP):
        return True
    if re.search(r"\bbag\b", tl) and "bag charm" not in tl:
        return True
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync Jellycat catalog, discover new plushies & upgrade SVG placeholders.")
    parser.add_argument("--refresh-images", action="store_true", help="Re-download existing local WebPs.")
    parser.add_argument("--skip-prices", action="store_true", help="Skip refreshing live market prices.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    args = parser.parse_args()

    jc = json.loads(JELLYCAT_JSON.read_text(encoding="utf-8"))
    prices: dict[str, float] = json.loads(PRICES_JSON.read_text(encoding="utf-8")) if PRICES_JSON.is_file() else {}

    svg_by_key = {jc_key(it["name"]): it for it in jc["items"] if it["image"].endswith(".svg")}
    existing_keys = {jc_key(it["name"]) for it in jc["items"]}
    used_ids = {it["id"] for it in jc["items"]}
    tasks: list[tuple[str, str]] = []
    upgraded = 0
    discovered = 0

    for url, fx in STOCKISTS:
        host = url.split("/")[2]
        for p in fetch_shopify_products(url):
            title = (p.get("title") or "").strip()
            tl = title.lower()
            if _is_non_plush_jellycat(tl):
                continue
            imgs = p.get("images") or []
            if not imgs or not imgs[0].get("src"):
                continue
            key = jc_key(title)
            if not key:
                continue
            handle = p.get("handle", "")
            prod_url = f"https://{host}/products/{handle}" if handle else f"https://{host}/collections/jellycat"
            img_src = imgs[0]["src"]
            price_val = None
            if p.get("variants") and p["variants"][0].get("price"):
                try:
                    pv = float(p["variants"][0]["price"])
                    if pv > 0:
                        price_val = round(pv * fx, 2)
                except Exception:
                    pass

            # 1. Upgrade existing SVG placeholder on exact normalized key match
            it = svg_by_key.pop(key, None)
            if it:
                tasks.append((it["id"], img_src))
                old_svg = IMAGES_DIR / f"{it['id']}.svg"
                if not args.dry_run and old_svg.exists():
                    old_svg.unlink()
                it["image"] = f"/images/{it['id']}.webp"
                it["sourceUrl"] = prod_url
                it["imageSourceUrl"] = img_src
                if price_val is not None:
                    it["priceSourceUrl"] = prod_url
                    if it["id"] not in prices:
                        prices[it["id"]] = price_val
                upgraded += 1
                continue

            # 2. Discover newly released Jellycat plushies not yet in catalog
            if key in existing_keys:
                continue
            clean_name = clean_jellycat_title(title)
            if len(clean_name) < 3:
                continue
            cid = classify_jellycat_collection(clean_name)
            iid = f"{cid}-{slugify(clean_name)}"
            if iid in used_ids:
                existing_keys.add(key)
                continue
            existing_keys.add(key)
            used_ids.add(iid)
            tasks.append((iid, img_src))
            if price_val is not None:
                prices[iid] = price_val
            jc["items"].append({
                "id": iid,
                "collectionId": cid,
                "name": clean_name,
                "series": COLLECTION_SERIES_LABEL.get(cid, "Animals & Friends"),
                "rarity": "Regular",
                "image": f"/images/{iid}.webp",
                "sourceUrl": prod_url,
                "imageSourceUrl": img_src,
                **({"priceSourceUrl": prod_url} if price_val is not None else {}),
            })
            discovered += 1

    queued_ids = {iid for iid, _ in tasks}
    repaired = 0
    for it in jc["items"]:
        img_rel = it.get("image", "")
        src = it.get("imageSourceUrl", "")
        if it["id"] not in queued_ids and img_rel.startswith("/images/") and img_rel.endswith(".webp") and src.startswith("http"):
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

    if (upgraded or discovered) and not args.dry_run:
        JELLYCAT_JSON.write_text(json.dumps(jc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if PRICES_JSON.is_file():
            PRICES_JSON.write_text(json.dumps(prices, indent=2) + "\n", encoding="utf-8")

    webps = sum(1 for i in jc["items"] if i["image"].endswith(".webp"))
    svgs = sum(1 for i in jc["items"] if i["image"].endswith(".svg"))
    print(
        f"Summary (Jellycat): {len(jc['collections'])} series, {len(jc['items'])} plushies "
        f"({webps} WebP, {svgs} SVG | discovered=+{discovered}, upgraded_svgs={upgraded}, repaired_imgs={repaired})"
    )

    if not args.skip_prices:
        pool = (
            fetch_store_prices("https://www.babycubby.com/collections/jellycat/products.json?limit=250&page={}", 3)
            + fetch_store_prices("https://pacifierkids.com/collections/jellycat/products.json?limit=250&page={}", 3)
            + fetch_store_prices("https://faoschwarz.com/collections/jellycat/products.json?limit=250&page={}", 2)
            + fetch_store_prices("https://southcoastbabyco.com/collections/jellycat/products.json?limit=250&page={}", 3)
            + fetch_store_prices("https://fernandfaunaboutique.com/collections/jellycat/products.json?limit=250&page={}", 2)
            + fetch_store_prices("https://www.babesta.com/collections/jellycat/products.json?limit=250&page={}", 2)
            + fetch_store_prices("https://www.kidly.co.uk/collections/jellycat/products.json?limit=250&page={}", 3, fx=1.27)
            + fetch_store_prices("https://www.babymori.com/collections/jellycat/products.json?limit=250&page={}", 4, fx=1.27)
            + fetch_store_prices("https://www.utilitygift.co.uk/collections/jellycat/products.json?limit=250&page={}", 2, fx=1.27)
            + fetch_store_prices("https://www.activebaby.ca/collections/jellycat/products.json?limit=250&page={}", 3, fx=0.72)
            + fetch_store_prices("https://kolkid.ca/collections/jellycat/products.json?limit=250&page={}", 3, fx=0.72)
            + fetch_store_prices("https://www.snugglebugz.ca/collections/jellycat/products.json?limit=250&page={}", 2, fx=0.72)
            + fetch_store_prices("https://www.dearbornbaby.com/collections/jellycat/products.json?limit=250&page={}", 2, fx=0.72)
            + fetch_store_prices("https://www.cherriebaby.com.au/collections/jellycat-retired/products.json?limit=250&page={}", 10, fx=0.65)
            + fetch_store_prices("https://www.daisyandhen.com.au/collections/jellycat/products.json?limit=250&page={}", 2, fx=0.65)
            + fetch_store_prices("https://www.thememo.com.au/collections/jellycat/products.json?limit=250&page={}", 2, fx=0.65)
            + fetch_store_prices("https://www.littlewhimsy.co.nz/collections/jellycat/products.json?limit=250&page={}", 2, fx=0.60)
        )
        refresh_shelf_prices("jellycat.json", pool, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
