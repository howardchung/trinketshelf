#!/usr/bin/env python3
"""Unified, reproducible Smiski catalog, image & price fetcher for TrinketShelf.

Builds and updates `public/data/smiski.json` from official and verified sources:
  1. Official Smiski website (`https://smiski.com/e/products/`):
     - Automatically discovers all Mini Figure series under the FIGURE section
       (Series 1–4, Toilet, Bath, Living, Bed, Yoga, Cheer, Museum, @Work,
       Dressing, Exercising, Moving, HIPPERS, Sunday, Birthday, Construction,
       plus any newly released future series).
     - Scrapes Bath Ball Vol. 1 & Vol. 2 figure lineups.
  2. Verified Shopify specialty retailers (`ri-son.com`, `gurashies.com`,
     `arttoyfamilia.com`):
     - Supplies real photos and live market prices for Secret figures (with
       official `smiski.com` secret silhouette fallback when no photo exists).
     - Supplies Hanging Figure -Christmas Style- and multi-variant Smiski
       accessories (Strap Accessories, Toothbrush Stands, Bobbing Head,
       Zipperbite, Plush, Touch Light, Embroidery Stickers).

Idempotent & additive:
  - Can generate `public/data/smiski.json` from scratch or update it in-place.
  - Preserves existing collection & item IDs so user tracking state never breaks.
  - Downloads and normalizes all images to 512x512 WebP on white studio canvas.
  - Refreshes live & estimated market prices in `public/data/prices.json` and
    `public/data/prices-estimated.json`.

Usage:
  python3 scripts/fetch_smiski.py                   # Full sync + prices
  python3 scripts/fetch_smiski.py --refresh-images  # Re-download local WebPs
  python3 scripts/fetch_smiski.py --skip-prices     # Catalog & images only
  python3 scripts/fetch_smiski.py --dry-run         # Preview without writing
"""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import unescape

from common import (
    IMAGES_DIR,
    PROJECT_ROOT,
    PUBLIC_DATA_DIR,
    download_and_normalize_image,
    fetch_shopify_products,
    fetch_store_prices,
    fetch_text,
    refresh_shelf_prices,
    slugify,
)

SMISKI_ORIGIN = "https://smiski.com"
SMISKI_PRODUCTS_URL = f"{SMISKI_ORIGIN}/e/products/"
SECRET_FALLBACK_IMG = f"{SMISKI_ORIGIN}/e/wp-content/uploads/2017/02/s3_secret-1.png"
SMISKI_JSON = PUBLIC_DATA_DIR / "smiski.json"

ACCENT = "#7CB342"
ACCENT_SOFT = "#F0F8E6"
ACCENT_TEXT = "#466B1F"
EMOJI = "💚"

# Canonical short names, emojis, release dates (YYYY-MM), and secret names
# keyed by the smiski.com product page slug.
SERIES_OVERRIDES: dict[str, dict[str, str]] = {
    "series-1": {
        "shortName": "Series 1",
        "releaseDate": "2015-10",
        "emoji": "1️⃣",
        "secretName": "Smiski Screaming (Secret)",
        "secretMatch": "series 1",
    },
    "series-2": {
        "shortName": "Series 2",
        "releaseDate": "2016-03",
        "emoji": "2️⃣",
        "secretName": "Smiski The Birth of Venus (Secret)",
        "secretMatch": "series 2",
    },
    "series-3": {
        "shortName": "Series 3",
        "releaseDate": "2016-09",
        "emoji": "3️⃣",
        "secretName": "Smiski The Thinker (Secret)",
        "secretMatch": "series 3",
    },
    "series-4": {
        "shortName": "Series 4",
        "releaseDate": "2017-02",
        "emoji": "4️⃣",
        "secretName": "Smiski Twin Angels (Secret)",
        "secretMatch": "series 4",
    },
    "toilet-series": {
        "shortName": "Toilet Series",
        "releaseDate": "2017-10",
        "emoji": "🧻",
        "secretName": "Smiski Water Fountain (Secret)",
        "secretMatch": "toilet",
    },
    "bath-series": {
        "shortName": "Bath Series",
        "releaseDate": "2017-10",
        "emoji": "🛁",
        "secretName": "Smiski Water Droplet (Secret)",
        "secretMatch": "bath series",
    },
    "living": {
        "shortName": "Living Series",
        "releaseDate": "2018-08",
        "emoji": "🛋️",
        "secretName": "Smiski Sunflower (Secret)",
        "secretMatch": "living",
    },
    "bed-series": {
        "shortName": "Bed Series",
        "releaseDate": "2019-07",
        "emoji": "🛏️",
        "secretName": "Smiski Crescent Moon (Secret)",
        "secretMatch": "bed series",
    },
    "yoga-series": {
        "shortName": "Yoga Series",
        "releaseDate": "2019-09",
        "emoji": "🧘",
        "secretName": "Smiski Twin Hearts (Secret)",
        "secretMatch": "yoga",
    },
    "cheerseries": {
        "shortName": "Cheer Series",
        "releaseDate": "2020-12",
        "emoji": "📣",
        "secretName": "Smiski Trophy Angel (Secret)",
        "secretMatch": "cheer",
    },
    "museumseries": {
        "shortName": "Museum Series",
        "releaseDate": "2020-12",
        "emoji": "🖼️",
        "secretName": "Smiski King Tut (Secret)",
        "secretMatch": "museum",
    },
    "work-series": {
        "shortName": "@Work Series",
        "releaseDate": "2022-02",
        "emoji": "💼",
        "secretName": "Smiski Lucky Cat (Secret)",
        "secretMatch": "work",
    },
    "dressing-series": {
        "shortName": "Dressing Series",
        "releaseDate": "2022-10",
        "emoji": "👕",
        "secretName": "Smiski Rabbit (Secret)",
        "secretMatch": "dressing",
    },
    "exercising-series": {
        "shortName": "Exercising Series",
        "releaseDate": "2023-05",
        "emoji": "🏋️",
        "secretName": "Smiski Flexing (Secret)",
        "secretMatch": "exercising",
    },
    "moving-series": {
        "shortName": "Moving Series",
        "releaseDate": "2024-01",
        "emoji": "📦",
        "secretName": "Smiski Teddy Bear (Secret)",
        "secretMatch": "moving",
    },
    "hippers-series": {
        "shortName": "HIPPERS",
        "releaseDate": "2024-09",
        "emoji": "📱",
        "secretName": "Smiski Headphones (Secret)",
        "secretMatch": "hippers",
    },
    "sunday-series": {
        "shortName": "Sunday Series",
        "releaseDate": "2025-02",
        "emoji": "☀️",
        "secretName": "Smiski Dog Walking (Secret)",
        "secretMatch": "sunday",
    },
    "birthday-series": {
        "shortName": "Birthday Series",
        "releaseDate": "2025-09",
        "emoji": "🎂",
        "secretName": "Smiski Birthday Candle (Secret)",
        "secretMatch": "birthday",
    },
    "construction-series": {
        "shortName": "Construction Series",
        "releaseDate": "2026-06",
        "emoji": "🚧",
        "secretName": "Smiski Traffic Cones (Secret)",
        "secretMatch": "construction",
    },
}

# Curated accessory & special series synced from Shopify variant data
# (title_substr, col_id, short_name, category, release_date, emoji, official_url)
SHOPIFY_SERIES_SPECS: list[tuple[str, str, str, str, str, str, str]] = [
    (
        "hanging figure christmas",
        "smiski-hanging-christmas",
        "Hanging Figure Christmas Style",
        "series",
        "2026-11",
        "🎄",
        f"{SMISKI_ORIGIN}/e/products/smiski-hangingfigure-christmas/",
    ),
    (
        "strap accessories series1",
        "smiski-acc-strap-series-1",
        "Strap Accessories Series 1",
        "accessories",
        "2025-05",
        "🪢",
        f"{SMISKI_ORIGIN}/e/products/accessories/",
    ),
    (
        "strap accessories series 2",
        "smiski-acc-strap-series-2",
        "Strap Accessories Series 2",
        "accessories",
        "2025-10",
        "🪢",
        f"{SMISKI_ORIGIN}/e/products/strap-accessories-series2/",
    ),
    (
        "strap accessories series 3",
        "smiski-acc-strap-series-3",
        "Strap Accessories Series 3",
        "accessories",
        "2026-02",
        "🪢",
        f"{SMISKI_ORIGIN}/e/products/strap-accessories-series3/",
    ),
    (
        "strap accessories series 4",
        "smiski-acc-strap-series-4",
        "Strap Accessories Series 4",
        "accessories",
        "2026-06",
        "🪢",
        f"{SMISKI_ORIGIN}/e/products/strap-accessories-series4/",
    ),
    (
        "toothbrush stands",
        "smiski-acc-toothbrush-stand",
        "Toothbrush Stands",
        "accessories",
        "2018-08",
        "🪥",
        f"{SMISKI_ORIGIN}/e/products/toothbrush-stand/",
    ),
    (
        "bobbing head",
        "smiski-acc-bobbing-head",
        "Bobbing Head",
        "accessories",
        "2020-07",
        "🟢",
        f"{SMISKI_ORIGIN}/e/products/bobbing-head/",
    ),
    (
        "zipperbite - vol. 2",
        "smiski-acc-zipperbite-vol2",
        "ZIPPERBITE Vol. 2",
        "accessories",
        "2025-04",
        "🤐",
        f"{SMISKI_ORIGIN}/e/products/zipperbite-smiski-vol2/",
    ),
    (
        "plush doll",
        "smiski-acc-plush",
        "Plush Doll",
        "accessories",
        "2025-08",
        "🧸",
        f"{SMISKI_ORIGIN}/e/products/plush/",
    ),
    (
        "plush keychain",
        "smiski-acc-plush-keychain",
        "Plush Keychain",
        "accessories",
        "2025-04",
        "🔑",
        f"{SMISKI_ORIGIN}/e/products/plush-key-chain/",
    ),
    (
        "touch light glow",
        "smiski-acc-touch-light",
        "Touch Light",
        "accessories",
        "2024-06",
        "💡",
        f"{SMISKI_ORIGIN}/e/products/touch-light/",
    ),
    (
        "embroidery sticker",
        "smiski-acc-embroidery-sticker",
        "Embroidery Stickers",
        "accessories",
        "2024-11",
        "🧵",
        f"{SMISKI_ORIGIN}/e/products/embroidery-sticker-series/",
    ),
]

BATH_BALL_PAGES: list[tuple[str, str, str, str]] = [
    ("bath-ball", "smiski-acc-bath-ball-1", "Bath Ball Vol. 1", "2019-07"),
    ("bathball2", "smiski-acc-bath-ball-2", "Bath Ball Vol. 2", "2019-12"),
]

SKIP_VARIANT_SUBSTRS = (
    "blind box",
    "bind box",
    "whole set",
    "full set",
    "fullset",
    "sealed",
    "confirmed figures",
    "default title",
)


def abs_smiski_url(src: str) -> str:
    src = src.strip()
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("/"):
        return SMISKI_ORIGIN + src
    return src


def clean_variant_name(vt: str) -> str:
    s = vt.strip()
    s = re.sub(r"\s*[-–]\s*opened\s*box\s*$", "", s, flags=re.I)
    s = re.sub(r"\s*\(opened\s*box\)\s*$", "", s, flags=re.I)
    s = re.sub(r"\s+opened\s*box\s*$", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" -–")
    return s


def discover_smiski_figure_pages() -> list[str]:
    """Return ordered list of product page URLs under FIGURE on smiski.com."""
    html = fetch_text(SMISKI_PRODUCTS_URL)
    body = html.split("<body", 1)[1] if "<body" in html else html
    fig_pos = body.find(">FIGURE<")
    oth_pos = body.find(">OTHER<")
    if fig_pos < 0 or oth_pos < 0:
        return []
    chunk = body[fig_pos:oth_pos]
    links = re.findall(r'href=["\']((?:https://smiski\.com)?/e/products/[^"\']+)["\']', chunk)
    seen: list[str] = []
    for link in links:
        full = abs_smiski_url(link).rstrip("/") + "/"
        if full not in seen:
            seen.append(full)
    return seen


def parse_smiski_page(url: str) -> tuple[str, list[tuple[str, str]], str]:
    """Parse a smiski.com product page -> (title, [(figure_name, img_url)], upload_yyyy_mm)."""
    html = fetch_text(url)
    t_match = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
    raw_title = unescape(t_match.group(1)).split(" - ")[0].strip() if t_match else ""
    body = html.split("<body", 1)[1] if "<body" in html else html

    holders = re.findall(
        r'<div[^>]+class=["\'][^"\']*centered-image-holder[^"\']*["\'][^>]*>(.*?)</div>',
        body,
        re.S | re.I,
    )
    figs: list[tuple[str, str]] = []
    seen_names: set[str] = set()
    upload_dt = ""
    for holder in holders:
        img_m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', holder, re.I)
        h_m = re.search(r"<h[45][^>]*>(.*?)</h[45]>", holder, re.S | re.I)
        if not img_m or not h_m:
            continue
        name = re.sub(r"<[^>]+>", " ", unescape(h_m.group(1)))
        name = re.sub(r"\s+", " ", name).strip()
        if not name or name.lower() in seen_names:
            continue
        seen_names.add(name.lower())
        img_url = abs_smiski_url(img_m.group(1))
        if not upload_dt:
            dt_m = re.search(r"/uploads/(\d{4})/(\d{2})/", img_url)
            if dt_m:
                upload_dt = f"{dt_m.group(1)}-{dt_m.group(2)}"
        figs.append((name, img_url))

    return raw_title, figs, upload_dt


def load_shopify_catalog_products() -> list[tuple[str, dict]]:
    """Fetch Smiski products from specialty Shopify stores for secret photos & accessories."""
    sources = [
        ("https://ri-son.com", "https://ri-son.com/collections/smiki-blind-box/products.json?limit=250&page=1"),
        ("https://ri-son.com", "https://ri-son.com/collections/smiski-accessories/products.json?limit=250&page=1"),
        ("https://gurashies.com", "https://gurashies.com/collections/smiskis/products.json?limit=250&page=1"),
        ("https://arttoyfamilia.com", "https://arttoyfamilia.com/collections/smiski/products.json?limit=250&page=1"),
    ]
    seen_handles: set[tuple[str, str]] = set()
    out: list[tuple[str, dict]] = []
    for origin, url in sources:
        for p in fetch_shopify_products(url):
            key = (origin, str(p.get("handle", "")))
            if key in seen_handles:
                continue
            seen_handles.add(key)
            out.append((origin, p))
    return out


def find_secret_photo(
    match_key: str,
    shopify_prods: list[tuple[str, dict]],
) -> tuple[str | None, str | None]:
    """Find a real photo & product URL for a series Secret figure from Shopify stores."""
    mk = match_key.lower()
    for origin, p in shopify_prods:
        tl = (p.get("title") or "").lower()
        if mk not in tl:
            continue
        # Avoid matching Strap Accessories when looking for main Series 1/2/3/4
        if mk.startswith("series ") and "strap" in tl:
            continue
        img_by_id = {im["id"]: im["src"] for im in (p.get("images") or []) if im.get("id") and im.get("src")}
        for v in p.get("variants") or []:
            vt = (v.get("title") or "").lower()
            if "secret" not in vt:
                continue
            if any(bad in vt for bad in ("whole set", "full set", "snowman", "mini secret")):
                continue
            img = (v.get("featured_image") or {}).get("src") or img_by_id.get(v.get("image_id"))
            if img:
                handle = p.get("handle", "")
                vid = v.get("id")
                purl = f"{origin}/products/{handle}" + (f"?variant={vid}" if vid else "") if handle else None
                return img, purl
    return None, None


def extract_shopify_variants(origin: str, p: dict) -> list[tuple[str, str, str, bool]]:
    """Return [(clean_name, img_url, variant_url, is_secret)] for confirmed variants."""
    img_by_id = {im["id"]: im["src"] for im in (p.get("images") or []) if im.get("id") and im.get("src")}
    fallback_img = (p.get("images") or [{}])[0].get("src")
    handle = p.get("handle", "")
    prod_url = f"{origin}/products/{handle}" if handle else origin

    out: list[tuple[str, str, str, bool]] = []
    seen: set[str] = set()
    for v in p.get("variants") or []:
        vt = (v.get("title") or "").strip()
        vtl = vt.lower()
        if any(bad in vtl for bad in SKIP_VARIANT_SUBSTRS):
            continue
        cname = clean_variant_name(vt)
        if not cname or cname.lower() in seen:
            continue
        img = (v.get("featured_image") or {}).get("src") or img_by_id.get(v.get("image_id")) or fallback_img
        if not img:
            continue
        seen.add(cname.lower())
        vid = v.get("id")
        vurl = f"{prod_url}?variant={vid}" if vid else prod_url
        is_secret = "secret" in vtl
        out.append((cname, img, vurl, is_secret))
    return out


def sync_smiski(refresh_images: bool = False, dry_run: bool = False) -> tuple[int, int]:
    """Build or incrementally update `public/data/smiski.json` and local WebP photos."""
    if SMISKI_JSON.is_file():
        data = json.loads(SMISKI_JSON.read_text(encoding="utf-8"))
    else:
        data = {"collections": [], "items": []}

    cols_by_id: dict[str, dict] = {c["id"]: c for c in data["collections"]}
    items_by_id: dict[str, dict] = {it["id"]: it for it in data["items"]}

    shopify_prods = load_shopify_catalog_products()
    figure_urls = discover_smiski_figure_pages()
    print(f"Discovered {len(figure_urls)} official FIGURE series on smiski.com, {len(shopify_prods)} Shopify listings.")

    download_tasks: list[tuple[str, str, bool]] = []
    added_cols = 0
    added_items = 0
    upgraded_imgs = 0

    def upsert_collection(
        cid: str,
        short_name: str,
        category: str,
        subtitle: str,
        release_date: str,
        emoji: str,
    ) -> None:
        nonlocal added_cols
        entry = {
            "id": cid,
            "name": f"Smiski · {short_name}",
            "shortName": short_name,
            "smiskiCategory": category,
            "subtitle": subtitle,
            **({"releaseDate": release_date} if release_date else {}),
            "maker": "Dreams Inc.",
            "accent": ACCENT,
            "accentSoft": ACCENT_SOFT,
            "accentText": ACCENT_TEXT,
            "emoji": emoji,
        }
        if cid not in cols_by_id:
            data["collections"].append(entry)
            cols_by_id[cid] = entry
            added_cols += 1
        else:
            cols_by_id[cid].update(entry)

    def upsert_item(
        iid: str,
        cid: str,
        name: str,
        series: str,
        rarity: str,
        source_url: str,
        img_url: str,
        price_source_url: str | None = None,
    ) -> None:
        nonlocal added_items, upgraded_imgs
        img_rel = f"/images/{iid}.webp"
        img_path = IMAGES_DIR / f"{iid}.webp"
        if iid not in items_by_id:
            item = {
                "id": iid,
                "collectionId": cid,
                "name": name,
                "series": series,
                "rarity": rarity,
                "image": img_rel,
                "sourceUrl": source_url,
                "imageSourceUrl": img_url,
                **({"priceSourceUrl": price_source_url} if price_source_url else {}),
            }
            data["items"].append(item)
            items_by_id[iid] = item
            added_items += 1
            download_tasks.append((iid, img_url, True))
        else:
            existing = items_by_id[iid]
            old_src = existing.get("imageSourceUrl", "")
            # Upgrade secret fallback image if a real Shopify photo is now available
            force = refresh_images
            if old_src == SECRET_FALLBACK_IMG and img_url != SECRET_FALLBACK_IMG:
                existing["imageSourceUrl"] = img_url
                force = True
                upgraded_imgs += 1
            elif not old_src and img_url:
                existing["imageSourceUrl"] = img_url
            if not existing.get("sourceUrl") and source_url:
                existing["sourceUrl"] = source_url
            if price_source_url and not existing.get("priceSourceUrl"):
                existing["priceSourceUrl"] = price_source_url
            if force or not img_path.is_file() or img_path.stat().st_size == 0:
                download_tasks.append((iid, existing.get("imageSourceUrl") or img_url, force))

    # 1. Official FIGURE series from smiski.com (fetched in parallel)
    parsed_pages: list[tuple[str, str, list[tuple[str, str]], str]] = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(parse_smiski_page, url): url for url in figure_urls}
        page_map: dict[str, tuple[str, list[tuple[str, str]], str]] = {}
        for fut in as_completed(futs):
            url = futs[fut]
            try:
                page_map[url] = fut.result()
            except Exception as exc:
                print(f"  WARN failed to parse {url}: {exc}")
        for url in figure_urls:
            if url in page_map:
                parsed_pages.append((url, *page_map[url]))

    for url, raw_title, figs, upload_dt in parsed_pages:
        if not figs:
            continue
        slug = url.rstrip("/").split("/")[-1]
        ov = SERIES_OVERRIDES.get(slug, {})
        short_name = ov.get("shortName") or raw_title or slug.replace("-", " ").title()
        if not short_name.lower().endswith(("series", "hippers")) and not re.match(r"^Series \d", short_name):
            short_name = f"{short_name} Series"
        release_date = ov.get("releaseDate") or upload_dt
        emoji = ov.get("emoji") or EMOJI
        cid = f"smiski-{slugify(slug)}"

        upsert_collection(
            cid=cid,
            short_name=short_name,
            category="series",
            subtitle=f"Mini Figure Series ({len(figs)} regular + 1 secret)",
            release_date=release_date,
            emoji=emoji,
        )

        for fig_name, img_url in figs:
            iid = f"{cid}-{slugify(fig_name)}"
            upsert_item(
                iid=iid,
                cid=cid,
                name=fig_name,
                series=short_name,
                rarity="Regular",
                source_url=url,
                img_url=img_url,
            )

        # Add Secret figure for this blind-box series
        secret_name = ov.get("secretName") or f"Smiski {short_name} (Secret)"
        secret_match = ov.get("secretMatch") or short_name.lower().replace(" series", "")
        sec_img, sec_price_url = find_secret_photo(secret_match, shopify_prods)
        upsert_item(
            iid=f"{cid}-secret",
            cid=cid,
            name=secret_name,
            series=short_name,
            rarity="Secret",
            source_url=url,
            img_url=sec_img or SECRET_FALLBACK_IMG,
            price_source_url=sec_price_url,
        )

    # 2. Bath Ball Vol. 1 & Vol. 2 from smiski.com
    for slug, cid, short_name, rel_date in BATH_BALL_PAGES:
        url = f"{SMISKI_ORIGIN}/e/products/{slug}/"
        try:
            _, figs, upload_dt = parse_smiski_page(url)
        except Exception as exc:
            print(f"  WARN failed to parse {url}: {exc}")
            continue
        if not figs:
            continue
        upsert_collection(
            cid=cid,
            short_name=short_name,
            category="accessories",
            subtitle=f"Bath Ball Mini Figures ({len(figs)} figures)",
            release_date=rel_date or upload_dt,
            emoji="🫧",
        )
        for fig_name, img_url in figs:
            iid = f"{cid}-{slugify(fig_name)}"
            upsert_item(
                iid=iid,
                cid=cid,
                name=fig_name,
                series=short_name,
                rarity="Regular",
                source_url=url,
                img_url=img_url,
            )

    # 3. Special & Accessory series from Shopify specialty retailers
    for substr, cid, short_name, category, rel_date, emoji, official_url in SHOPIFY_SERIES_SPECS:
        matched_prod: tuple[str, dict] | None = None
        for origin, p in shopify_prods:
            if substr in (p.get("title") or "").lower():
                variants = extract_shopify_variants(origin, p)
                if len(variants) >= 2:
                    matched_prod = (origin, p)
                    break
        if not matched_prod:
            continue
        origin, p = matched_prod
        variants = extract_shopify_variants(origin, p)
        has_sec = any(v[3] for v in variants)
        reg_count = sum(1 for v in variants if not v[3])
        subtitle = (
            f"Blind Box Series ({reg_count} regular + 1 secret)"
            if (category == "series" and has_sec)
            else f"Accessories ({reg_count} regular + 1 secret)"
            if has_sec
            else f"Accessories ({len(variants)} items)"
        )
        upsert_collection(
            cid=cid,
            short_name=short_name,
            category=category,
            subtitle=subtitle,
            release_date=rel_date,
            emoji=emoji,
        )
        for vname, img_url, vurl, is_sec in variants:
            if is_sec and "(secret)" not in vname.lower() and "secret" not in vname.lower():
                display_name = f"{vname} (Secret)"
            elif is_sec and vname.lower() == "secret":
                display_name = f"Smiski {short_name} (Secret)"
            else:
                display_name = vname
            iid = f"{cid}-secret" if is_sec else f"{cid}-{slugify(vname)}"
            upsert_item(
                iid=iid,
                cid=cid,
                name=display_name,
                series=short_name,
                rarity="Secret" if is_sec else "Regular",
                source_url=official_url,
                img_url=img_url,
                price_source_url=vurl,
            )

    # 4. Download and normalize all queued WebP images
    if download_tasks and not dry_run:
        print(f"Downloading & normalizing {len(download_tasks)} Smiski photos...")
        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = {
                pool.submit(
                    download_and_normalize_image,
                    url,
                    IMAGES_DIR / f"{iid}.webp",
                    overwrite=force,
                ): iid
                for iid, url, force in download_tasks
            }
            for fut in as_completed(futs):
                try:
                    fut.result()
                except Exception as exc:
                    print(f"  WARN image {futs[fut]}: {exc}")

    if not dry_run:
        SMISKI_JSON.parent.mkdir(parents=True, exist_ok=True)
        SMISKI_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        f"Summary (Smiski): {len(data['collections'])} series, {len(data['items'])} items "
        f"(+{added_cols} series, +{added_items} items, upgraded_imgs={upgraded_imgs})"
    )
    return added_cols, added_items


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync Smiski catalog, photos & live prices.")
    parser.add_argument("--refresh-images", action="store_true", help="Re-download existing local WebPs.")
    parser.add_argument("--skip-prices", action="store_true", help="Skip refreshing live market prices.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    args = parser.parse_args()

    sync_smiski(refresh_images=args.refresh_images, dry_run=args.dry_run)

    if not args.skip_prices:
        pool = (
            fetch_store_prices("https://ri-son.com/collections/smiki-blind-box/products.json?limit=250&page={}", 2)
            + fetch_store_prices("https://ri-son.com/collections/smiski-accessories/products.json?limit=250&page={}", 2)
            + fetch_store_prices("https://gurashies.com/collections/smiskis/products.json?limit=250&page={}", 2)
            + fetch_store_prices("https://arttoyfamilia.com/collections/smiski/products.json?limit=250&page={}", 2)
        )
        refresh_shelf_prices("smiski.json", pool, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
