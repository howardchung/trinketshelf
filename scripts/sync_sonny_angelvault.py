#!/usr/bin/env python3
"""Sync missing vintage/limited Sonny Angel series and secret variants from Angel Vault Tracker.

Data source:
  - https://angelvaulttracker.com/app/data/sonnies.js
  - https://angelvaulttracker.com/app/data/sonny_image_map.js
  - Official transparent PNGs (/sonny_png_library/...) and 20th Anniversary Book pages
    (/app/assets/pages/page-XXX.png) when an item has no standalone PNG or a broken PNG.

Idempotent and additive:
  - Never removes or re-IDs existing TrinketShelf items (preserves user collection state).
  - Backfills missing secret/lucky variants in 6 matched series.
  - Adds 27 classic vintage & limited blind-box series to sonny-vintage.json and sonny-limited.json.
"""

from __future__ import annotations

import io
import json
import re
import ssl
import subprocess
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PUBLIC_DATA_DIR = PROJECT_ROOT / "public" / "data"
PUBLIC_IMG_DIR = PROJECT_ROOT / "public" / "images"

AV_ORIGIN = "https://angelvaulttracker.com"
AV_SONNIES_URL = f"{AV_ORIGIN}/app/data/sonnies.js"
AV_IMGMAP_URL = f"{AV_ORIGIN}/app/data/sonny_image_map.js"
AV_MANUAL_URL = f"{AV_ORIGIN}/app/data/manual_overrides.js"
TOYSEZ_FALLBACK = "https://toysez.com/collections/sonny-angel"

CTX = ssl.create_default_context()
HEADERS = {"User-Agent": "Mozilla/5.0"}

# (av_series_name, target_json_filename, collection_id, display_name, release_date, accent, accent_soft, accent_text, emoji)
NEW_SERIES_SPECS: list[tuple[str, str, str, str, str, str, str, str, str]] = [
    # --- Early Holiday Vintage -> sonny-vintage.json ---
    ("Christmas Series 2006", "sonny-vintage.json", "sonny-vin-christmas-series-2006", "Sonny Angel · Christmas Series (2006)", "2006-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Series 2007", "sonny-vintage.json", "sonny-vin-christmas-series-2007", "Sonny Angel · Christmas Series (2007)", "2007-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Series 2008", "sonny-vintage.json", "sonny-vin-christmas-series-2008", "Sonny Angel · Christmas Series (2008)", "2008-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Series 2009", "sonny-vintage.json", "sonny-vin-christmas-series-2009", "Sonny Angel · Christmas Series (2009)", "2009-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Series 2010", "sonny-vintage.json", "sonny-vin-christmas-series-2010", "Sonny Angel · Christmas Series (2010)", "2010-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Ornament Series 2014", "sonny-vintage.json", "sonny-vin-christmas-ornament-series-2014", "Sonny Angel · Christmas Ornament Series (2014)", "2014-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Ornament Laduree Patisseries Collection", "sonny-vintage.json", "sonny-vin-christmas-ornament-laduree-2015", "Sonny Angel · Christmas Ornament Ladurée (2015)", "2015-10", "#D16B8A", "#FDEEF3", "#8E3150", "🎀"),
    ("Halloween Series 2007", "sonny-vintage.json", "sonny-vin-halloween-series-2007", "Sonny Angel · Halloween Series (2007)", "2007-09", "#D97724", "#FEF2E6", "#8F470E", "🎃"),
    ("Easter Series 2012", "sonny-vintage.json", "sonny-vin-easter-series-2012", "Sonny Angel · Easter Series (2012)", "2012-03", "#7FA858", "#F1F7EB", "#4B6B2E", "🐣"),
    ("Easter Series 2014", "sonny-vintage.json", "sonny-vin-easter-series-2014", "Sonny Angel · Easter Series (2014)", "2014-03", "#7FA858", "#F1F7EB", "#4B6B2E", "🐣"),
    ("Valentine's Day Series 2009", "sonny-vintage.json", "sonny-vin-valentines-day-2009", "Sonny Angel · Valentine's Day Series (2009)", "2009-01", "#E05A7A", "#FDECEF", "#962945", "💝"),
    ("Valentine's Day Series 2013/ Chocolate Series", "sonny-vintage.json", "sonny-vin-valentines-day-2013", "Sonny Angel · Valentine's Day / Chocolate (2013)", "2013-01", "#8C5239", "#F6ECE8", "#5A301F", "🍫"),
    ("Valentine's Day Series 2015", "sonny-vintage.json", "sonny-vin-valentines-day-2015", "Sonny Angel · Valentine's Day Series (2015)", "2015-01", "#E05A7A", "#FDECEF", "#962945", "💝"),
    # --- Anniversary & Major Limited Sets -> sonny-limited.json ---
    ("11th Anniversary Series", "sonny-limited.json", "sonny-lim-11th-anniversary", "Sonny Angel · 11th Anniversary Series", "2015-05", "#E86A7D", "#FDECEF", "#A83247", "🎂"),
    ("12th Anniversary Series", "sonny-limited.json", "sonny-lim-12th-anniversary", "Sonny Angel · 12th Anniversary Series", "2016-05", "#E86A7D", "#FDECEF", "#A83247", "🎂"),
    ("15th Anniversary Robby Angel", "sonny-limited.json", "sonny-lim-15th-anniversary-robby", "Sonny Angel · 15th Anniversary Robby Angel", "2019-05", "#E86A7D", "#FDECEF", "#A83247", "🎉"),
    ("Crown Series", "sonny-limited.json", "sonny-lim-crown-series", "Sonny Angel · Crown Series", "2012-05", "#D49B38", "#FDF6E7", "#8A6015", "👑"),
    ("T-Shirt Series", "sonny-limited.json", "sonny-lim-t-shirt-series", "Sonny Angel · T-Shirt Series", "2014-05", "#5B8EC9", "#ECF3FA", "#2D598A", "👕"),
    ("T-shirt Series 1300K Version", "sonny-limited.json", "sonny-lim-t-shirt-series-1300k-version", "Sonny Angel · T-Shirt Series 1300K Version", "2014-05", "#5B8EC9", "#ECF3FA", "#2D598A", "👕"),
    ("Chinoiserie Series", "sonny-limited.json", "sonny-lim-chinoiserie-series", "Sonny Angel · Chinoiserie Series", "2018-01", "#C64545", "#FDECEC", "#8F2222", "🏮"),
    ("Beach Series - Hawaii Version -", "sonny-limited.json", "sonny-lim-beach-hawaii-version", "Sonny Angel · Beach Series - Hawaii Version", "2013-07", "#3D9BB5", "#E8F6FA", "#1F6478", "🌺"),
    ("Summer Series Huntington Beach Version 2014", "sonny-limited.json", "sonny-lim-summer-huntington-beach-2014", "Sonny Angel · Summer Huntington Beach (2014)", "2014-07", "#3D9BB5", "#E8F6FA", "#1F6478", "🏄"),
    ("Sonny Angel Cafe Series", "sonny-limited.json", "sonny-lim-sonny-angel-cafe", "Sonny Angel · Sonny Angel Cafe Series", "2014-04", "#9E6B47", "#F7EFEA", "#633F26", "☕"),
    ("Strong Current Series", "sonny-limited.json", "sonny-lim-strong-current", "Sonny Angel · Strong Current Series", "2013-07", "#3D9BB5", "#E8F6FA", "#1F6478", "🌊"),
    ("H Family Series", "sonny-limited.json", "sonny-lim-h-family", "Sonny Angel · H Family Series", "2017-01", "#E86A7D", "#FDECEF", "#A83247", "🏠"),
    ("Chinese Festival", "sonny-limited.json", "sonny-lim-chinese-festival", "Sonny Angel · Chinese Festival", "2019-01", "#C64545", "#FDECEC", "#8F2222", "🧧"),
    ("Lucky Meow Meow Series", "sonny-limited.json", "sonny-lim-lucky-meow-meow", "Sonny Angel · Lucky Meow Meow Series", "2019-08", "#E07A5F", "#FDEFE9", "#94422B", "🐱"),
    ("Happy New Year Series 2021", "sonny-limited.json", "sonny-lim-happy-new-year-2021", "Sonny Angel · Happy New Year (2021)", "2020-12", "#C64545", "#FDECEC", "#8F2222", "🎍"),
    ("Happy New Year Series 2023", "sonny-limited.json", "sonny-lim-happy-new-year-2023", "Sonny Angel · Happy New Year (2023)", "2022-12", "#C64545", "#FDECEC", "#8F2222", "🎍"),
    ("Animal Series Ver. 1 Special Color", "sonny-limited.json", "sonny-lim-animal-series-ver-1-special-color", "Sonny Angel · Animal Series ver.1 Special Color", "2007-05", "#E86A7D", "#FDECEF", "#A83247", "🌈"),
    ("Animal Series Ver. 2 Special Color", "sonny-limited.json", "sonny-lim-animal-series-ver-2-special-color", "Sonny Angel · Animal Series ver.2 Special Color", "2007-05", "#E86A7D", "#FDECEF", "#A83247", "🌈"),
    # --- Missed Archive Variant Series -> sonny-archive.json (specialCollections/specialItems) ---
    ("Bobbing Head Limited Color Ver.", "sonny-archive.json", "sonny-spc-av-bobbing-head-limited-color-ver", "Sonny Angel · Bobbing Head Limited Color Ver.", "2008", "#C97B63", "#FAF0EC", "#874532", "✨"),
    ("Bobbing Head Vivid Color Ver.", "sonny-archive.json", "sonny-spc-av-bobbing-head-vivid-color-ver", "Sonny Angel · Bobbing Head Vivid Color Ver.", "2008", "#C97B63", "#FAF0EC", "#874532", "✨"),
    ("Bobbing Head Series 2", "sonny-archive.json", "sonny-spc-av-bobbing-head-series-2", "Sonny Angel · Bobbing Head Series 2", "2008", "#C97B63", "#FAF0EC", "#874532", "✨"),
    ("Francfranc Christmas Series 2007", "sonny-archive.json", "sonny-spc-av-francfranc-christmas-series-2007", "Sonny Angel · Francfranc Christmas Series 2007", "2007-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Series 2008 Sample", "sonny-archive.json", "sonny-spc-av-christmas-series-2008-sample", "Sonny Angel · Christmas Series 2008 Sample", "2008-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("NYLON 15th Anniversary Series", "sonny-archive.json", "sonny-spc-av-nylon-15th-anniversary-series", "Sonny Angel · NYLON 15th Anniversary Series", "2019", "#C97B63", "#FAF0EC", "#874532", "✨"),
    ("Decoppin Animal Series Ver. 1", "sonny-archive.json", "sonny-spc-av-decoppin-animal-series-ver-1", "Sonny Angel · Decoppin Animal Series Ver. 1", "2006", "#E86A7D", "#FDECEF", "#A83247", "🐾"),
]

# Backfill specific missing secret/lucky figures in 6 matched series
# (target_json, collection_id, series_label, av_series, list of (av_name_match, display_name, rarity))
BACKFILL_SPECS: list[tuple[str, str, str, str, list[tuple[str, str, str]]]] = [
    (
        "sonny-limited.json",
        "sonny-lim-japanese-good-luck-2021",
        "Japanese Good Luck(2021)",
        "Japanese Good Luck(2021)",
        [
            ("Lucky Daruma Victory", "Lucky Daruma Victory", "Lucky"),
            ("Lucky Daruma Great Blessing", "Lucky Daruma Great Blessing", "Lucky"),
            ("Lucky Daruma Love", "Lucky Daruma Love", "Lucky"),
            ("Lucky Daruma Good Luck", "Lucky Daruma Good Luck", "Lucky"),
        ],
    ),
    (
        "sonny-limited.json",
        "sonny-lim-gifts-of-love-2024",
        "Gifts of Love(2024)",
        "Gifts of Love Series",
        [
            ("Love Red Rabbit", "Love Red Rabbit", "Secret"),
            ("Love Pink Rabbit", "Love Pink Rabbit", "Secret"),
        ],
    ),
    (
        "sonny-limited.json",
        "sonny-lim-christmas-ornament-2022",
        "Christmas Ornament(2022)",
        "Sonny Angel Christmas Ornament(2022)",
        [
            ("Blue Bear", "Blue Bear (Secret)", "Secret"),
            ("Rabbit", "Rabbit (Secret)", "Secret"),
        ],
    ),
    (
        "sonny-limited.json",
        "sonny-lim-winter-wonderland-2023",
        "Winter Wonderland(2023)",
        "Winter Wonderland Series",
        [
            ("Snow Fairy Lop Ear Rabbit", "Snow Fairy Lop Ear Rabbit", "Secret"),
            ("Snow Fairy Mouse", "Snow Fairy Mouse", "Secret"),
        ],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-easter-series-2016",
        "Easter Series (2016)",
        "Easter Series 2016",
        [
            ("Easter Egg", "Easter Egg (Secret)", "Secret"),
        ],
    ),
    (
        "sonny-limited.json",
        "sonny-lim-advent-calendar-2025",
        "Advent Calendar(2025)",
        "Advent Calendar(2025)",
        [
            ("Red Bear", "Red Bear (Secret)", "Secret"),
            ("Red Robby Angel", "Red Robby Angel", "Secret"),
        ],
    ),
    (
        "sonny-limited.json",
        "sonny-lim-new-year-card",
        "New Year Card",
        "Dreams Inc. New Year Card Figures",
        [
            ("Uribou 2019", "Uribou 2019", "Special"),
            ("Mouse 2020", "Mouse 2020", "Special"),
            ("Cow 2021", "Cow 2021", "Special"),
            ("Tiger 2022", "Tiger 2022", "Special"),
            ("Robby 2023", "Robby 2023", "Secret"),
            ("Dragon 2024", "Dragon 2024", "Special"),
        ],
    ),
    (
        "sonny-limited.json",
        "sonny-lim-animal-series-ver-3-special-color",
        "Animal Series ver.3 Special Color",
        "Animal Series Ver. 3 Special Color",
        [("Unicorn", "Unicorn (Secret)", "Secret")],
    ),
    (
        "sonny-regular.json",
        "sonny-birthday-bear",
        "Birthday Bear",
        "Birthday Gift -Bear-",
        [("Aurora Robby Angel", "Aurora Robby Angel", "Secret")],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-valentine-s-chocolate-2016",
        "Valentine's Chocolate (2016)",
        "Chocolate Series 2016",
        [("Orange Chocolate", "Orange Chocolate (Secret)", "Secret")],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-christmas-series-2011",
        "Christmas Series (2011)",
        "Christmas Series 2011",
        [("Cross Pendant", "Cross Pendant", "Special")],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-christmas-series-2012",
        "Christmas Series (2012)",
        "Christmas Series 2012",
        [("Reindeer", "Reindeer (Secret)", "Secret")],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-christmas-series-2013",
        "Christmas Series (2013)",
        "Christmas Series 2013",
        [("Reindeer", "Reindeer (Secret)", "Secret")],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-christmas-series-2015",
        "Christmas Series (2015)",
        "Christmas Series 2015",
        [("Santa Claus", "Santa Claus (Secret)", "Secret")],
    ),
    (
        "sonny-limited.json",
        "sonny-lim-christmas-series-2016",
        "Christmas Series 2016",
        "Christmas Series 2016",
        [("Reindeer", "Reindeer (Secret)", "Secret")],
    ),
    (
        "sonny-limited.json",
        "sonny-lim-christmas-series-2017",
        "Christmas Series 2017",
        "Christmas Series 2017",
        [("Reindeer Plushie", "Reindeer Plushie (Secret)", "Secret")],
    ),
    (
        "sonny-limited.json",
        "sonny-lim-christmas-series-2018",
        "Christmas Series 2018",
        "Christmas Series 2018",
        [("Classic Reindeer", "Classic Reindeer (Secret)", "Secret")],
    ),
    (
        "sonny-archive.json",
        "sonny-art-collaboration-with-cai",
        "Collaboration with Cai",
        "Collaboration with Kangyong Cai",
        [("Brave as me Limited Color", "Brave as me Limited Color", "Secret")],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-halloween-series-2014",
        "Halloween Series (2014)",
        "Halloween Series 2014",
        [("Witch", "Witch (Secret)", "Secret")],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-halloween-series-2015",
        "Halloween Series (2015)",
        "Halloween Series 2015",
        [("Skeleton", "Skeleton (Secret)", "Secret")],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-halloween-series-2016",
        "Halloween Series (2016)",
        "Halloween Series 2016",
        [("Pumpkin", "Pumpkin (Secret)", "Secret")],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-dreamy-halloween-2018",
        "Dreamy Halloween (2018)",
        "Halloween Series 2018",
        [("Witch", "Pastel Witch (Secret)", "Secret")],
    ),
    (
        "sonny-limited.json",
        "sonny-lim-ladur-e-p-tisserie-collection",
        "Ladurée Pâtisserie Collection",
        "Ladurée Pâtisserie Collection",
        [("Mini Marie-Antoinette", "Mini Marie-Antoinette", "Secret")],
    ),
    (
        "sonny-vintage.json",
        "sonny-vin-easter-series-2018-egg-paint",
        "Easter Series (2018) · Egg Paint",
        "Easter Series",
        [("Robhy Hot Angel", "Easter Robby Angel (2018)", "Secret")],
    ),
]


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def fetch_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15, context=CTX) as resp:
        return resp.read()


def fetch_js_json(url: str):
    txt = fetch_bytes(url).decode("utf-8")
    return json.loads(txt.split("=", 1)[1].strip().rstrip(";"))


def fetch_manual_overrides() -> dict[str, dict]:
    """Evaluate angelvaulttracker.com/app/data/manual_overrides.js via Node to extract SONNY_MANUAL_OVERRIDES.items."""
    js_code = fetch_bytes(AV_MANUAL_URL).decode("utf-8")
    runner = (
        "global.window = {};\n"
        + js_code
        + "\nprocess.stdout.write(JSON.stringify((window.SONNY_MANUAL_OVERRIDES && window.SONNY_MANUAL_OVERRIDES.items) || {}));"
    )
    out = subprocess.check_output(["node", "-e", runner], text=True)
    return json.loads(out)


def ink_ratio(im: Image.Image) -> float:
    rgba = im.convert("RGBA")
    w, h = rgba.size
    if w == 0 or h == 0:
        return 0.0
    px = rgba.getdata()
    ink = sum(1 for r, g, b, a in px if a > 20 and not (r > 245 and g > 245 and b > 245))
    return 100.0 * ink / (w * h)


_PAGE_CACHE: dict[str, Image.Image] = {}


def get_book_page(rel_page: str) -> tuple[Image.Image, str]:
    clean = rel_page.lstrip("./")
    url = f"{AV_ORIGIN}/app/{clean}"
    if url not in _PAGE_CACHE:
        _PAGE_CACHE[url] = Image.open(io.BytesIO(fetch_bytes(url))).convert("RGBA")
    return _PAGE_CACHE[url], url


def resolve_manual_art_url(av_id: str, manual_overrides: dict[str, dict]) -> str | None:
    ov = manual_overrides.get(av_id) or {}
    art_path = ov.get("artPath")
    if not art_path:
        return None
    clean = art_path.lstrip("./")
    return f"{AV_ORIGIN}/{urllib.parse.quote(clean, safe='/')}"


def download_av_image(
    av_item: dict,
    imgmap: dict,
    manual_overrides: dict[str, dict],
    out_path: Path,
) -> str | None:
    """Download the exact image shown on angelvaulttracker.com:
    1. SONNY_MANUAL_OVERRIDES.items[id].artPath (highest priority — website overrides)
    2. SONNY_IMAGE_MAP[id].path
    3. 20th Anniversary Book page crop
    """
    av_id = av_item["id"]

    # 1. Website manual override artwork (exact match to what angelvaulttracker.com displays)
    manual_url = resolve_manual_art_url(av_id, manual_overrides)
    if manual_url:
        try:
            im = Image.open(io.BytesIO(fetch_bytes(manual_url))).convert("RGBA")
            if ink_ratio(im) >= 4.0:
                im.thumbnail((480, 480), Image.Resampling.LANCZOS)
                im.save(out_path, "WEBP", quality=86)
                return manual_url
        except Exception:
            pass

    # 2. Standalone PNG library
    if av_id in imgmap and imgmap[av_id].get("path"):
        rel = imgmap[av_id]["path"].lstrip("./")
        url = f"{AV_ORIGIN}/{urllib.parse.quote(rel, safe='/')}"
        try:
            im = Image.open(io.BytesIO(fetch_bytes(url))).convert("RGBA")
            if ink_ratio(im) >= 4.0:
                im.thumbnail((480, 480), Image.Resampling.LANCZOS)
                im.save(out_path, "WEBP", quality=86)
                return url
        except Exception:
            pass

    # 3. Book page crop fallback
    img_meta = av_item.get("image") or {}
    if isinstance(img_meta, dict) and img_meta.get("page"):
        try:
            pg, pg_url = get_book_page(img_meta["page"])
            pw, ph = pg.size
            x = int(img_meta.get("x", 0))
            y = int(img_meta.get("y", 0))
            left = max(0, x)
            top = max(0, y)
            right = min(pw, x + 155)
            bottom = min(ph, y + 235)
            crop = pg.crop((left, top, right, bottom))
            cw, ch = crop.size
            side = max(cw, ch) + 20
            sq = Image.new("RGBA", (side, side), (255, 255, 255, 255))
            sq.paste(crop, ((side - cw) // 2, (side - ch) // 2), crop)
            sq.thumbnail((480, 480), Image.Resampling.LANCZOS)
            sq.save(out_path, "WEBP", quality=86)
            return pg_url
        except Exception:
            pass
    return None


def infer_rarity(name: str, av_item: dict, is_dup_name: bool) -> str:
    nl = name.lower()
    if "robby" in nl or "secret" in nl or av_item.get("isSecret") or is_dup_name:
        return "Secret"
    if "lucky" in nl and "lucky cat" not in nl and "lucky meow" not in nl:
        return "Lucky"
    return "Special"


def main() -> None:
    print("Fetching Angel Vault Tracker catalog, image map, and manual overrides...")
    av_items = fetch_js_json(AV_SONNIES_URL)
    imgmap = fetch_js_json(AV_IMGMAP_URL)
    manual_overrides = fetch_manual_overrides()
    print(f"  Loaded {len(av_items)} items, {len(imgmap)} image-map entries, {len(manual_overrides)} manual overrides")
    av_by_ser: dict[str, list[dict]] = defaultdict(list)
    for x in av_items:
        av_by_ser[x.get("series", "")].append(x)

    # Load target catalog files + all existing Sonny Angel series names for auto-dedup
    files: dict[str, dict] = {}
    for fn in ("sonny-regular.json", "sonny-vintage.json", "sonny-limited.json", "sonny-archive.json"):
        files[fn] = json.loads((PUBLIC_DATA_DIR / fn).read_text(encoding="utf-8"))

    def get_lists(fn: str, col_id: str) -> tuple[list[dict], list[dict]]:
        data = files[fn]
        if fn == "sonny-archive.json":
            if col_id.startswith("sonny-art-"):
                return data["artistCollections"], data["artistItems"]
            if col_id.startswith("sonny-unr-"):
                return data["unrefinedCollections"], data["unrefinedItems"]
            return data["specialCollections"], data["specialItems"]
        return data["collections"], data["items"]

    # Helper to upgrade an already-existing Angel Vault item if manual_overrides has a better artPath
    upgraded_overrides = 0

    def maybe_upgrade_existing(existing_item: dict, av_it: dict) -> None:
        nonlocal upgraded_overrides
        manual_url = resolve_manual_art_url(av_it["id"], manual_overrides)
        if not manual_url or existing_item.get("imageSourceUrl") == manual_url:
            return
        out_img = PUBLIC_IMG_DIR / f"{existing_item['id']}.webp"
        try:
            im = Image.open(io.BytesIO(fetch_bytes(manual_url))).convert("RGBA")
            if ink_ratio(im) >= 4.0:
                im.thumbnail((480, 480), Image.Resampling.LANCZOS)
                im.save(out_img, "WEBP", quality=86)
                existing_item["image"] = f"/images/{existing_item['id']}.webp"
                existing_item["imageSourceUrl"] = manual_url
                upgraded_overrides += 1
        except Exception:
            pass

    # --- Part A: Backfill matched series ---
    backfilled = 0
    for fn, col_id, ser_label, av_ser, targets in BACKFILL_SPECS:
        _, items_list = get_lists(fn, col_id)
        existing_by_id = {it["id"]: it for it in items_list}
        av_list = av_by_ser.get(av_ser, [])
        for av_name_match, disp_name, rarity in targets:
            new_id = f"{col_id}-{slugify(disp_name)}"
            matches = [x for x in av_list if x.get("name", "").lower() == av_name_match.lower()]
            if not matches:
                continue
            av_it = matches[-1]
            if new_id in existing_by_id:
                maybe_upgrade_existing(existing_by_id[new_id], av_it)
                continue
            out_img = PUBLIC_IMG_DIR / f"{new_id}.webp"
            src_img_url = download_av_image(av_it, imgmap, manual_overrides, out_img)
            if not src_img_url:
                continue
            new_obj = {
                "id": new_id,
                "collectionId": col_id,
                "name": disp_name,
                "series": ser_label,
                "rarity": rarity,
                "image": f"/images/{new_id}.webp",
                "sourceUrl": f"{AV_ORIGIN}/",
                "imageSourceUrl": src_img_url,
                "priceSourceUrl": TOYSEZ_FALLBACK,
            }
            items_list.append(new_obj)
            existing_by_id[new_id] = new_obj
            backfilled += 1
            print(f"  [BACKFILL] {col_id}: +{disp_name}")

    # --- Part B: Add missing vintage, limited & variant series ---
    added_cols = 0
    added_items = 0
    for av_ser, fn, col_id, col_name, rel_date, accent, accent_soft, accent_text, emoji in NEW_SERIES_SPECS:
        cols_list, items_list = get_lists(fn, col_id)
        existing_col_ids = {c["id"] for c in cols_list}
        existing_by_id = {it["id"]: it for it in items_list}
        av_list = av_by_ser.get(av_ser, [])
        if not av_list:
            print(f"  [SKIP] No items found in Angel Vault for {av_ser}")
            continue

        if col_id not in existing_col_ids:
            cols_list.append({
                "id": col_id,
                "name": col_name,
                "subtitle": f"Sonny Angel · {av_ser}",
                "maker": "Dreams Inc.",
                "accent": accent,
                "accentSoft": accent_soft,
                "accentText": accent_text,
                "emoji": emoji,
                "releaseDate": rel_date,
            })
            added_cols += 1

        seen_names: dict[str, int] = defaultdict(int)
        ser_short = col_name.replace("Sonny Angel · ", "")
        for av_it in av_list:
            raw_name = (av_it.get("name") or "").strip()
            if not raw_name:
                continue
            seen_names[raw_name.lower()] += 1
            is_dup = seen_names[raw_name.lower()] > 1
            disp_name = f"{raw_name} (Secret)" if is_dup else raw_name
            iid = f"{col_id}-{slugify(disp_name)}"
            if iid in existing_by_id:
                maybe_upgrade_existing(existing_by_id[iid], av_it)
                continue
            out_img = PUBLIC_IMG_DIR / f"{iid}.webp"
            src_img_url = download_av_image(av_it, imgmap, manual_overrides, out_img)
            if not src_img_url:
                print(f"  [WARN] No image for {iid}")
                continue
            rarity = infer_rarity(disp_name, av_it, is_dup)
            new_obj = {
                "id": iid,
                "collectionId": col_id,
                "name": disp_name,
                "series": ser_short,
                "rarity": rarity,
                "image": f"/images/{iid}.webp",
                "sourceUrl": f"{AV_ORIGIN}/",
                "imageSourceUrl": src_img_url,
                "priceSourceUrl": TOYSEZ_FALLBACK,
            }
            items_list.append(new_obj)
            existing_by_id[iid] = new_obj
            added_items += 1
        print(f"  [SERIES  ] {col_name}: synced ({len(av_list)} in AV)")

    # --- Part C: Auto-sync ALL remaining Angel Vault series (except internal QA queue & already-covered aliases) into sonny-archive.json ---
    SKIP_SERIES = {
        "Page 39 Review Queue",
        "Cactus Series", "Creatures Series", "Harvest Series", "NewYork Series",
        "Chocolate Series 2016", "Dreams Inc. New Year Card Figures", "Marguerite",
        "Unrefined Flower Series", "Unrefined Fruit Series", "Unrefined Marine Series",
        "Unrefined Vegetable Series", "Easter Series", "Halloween Series 2021 Additional Secret",
        "Christmas Ornament Laduree Patisseries Collection",
    }
    STOP_T = {"sonny", "angel", "series", "edition", "collection", "mini", "figure", "the", "of", "in", "ver", "version", "and"}

    def norm_ser(s: str) -> set[str]:
        return set(re.sub(r"[^a-z0-9]+", " ", s.lower()).split()) - STOP_T

    # Gather all existing Sonny Angel series names across all 5 files
    all_existing_ser: list[tuple[str, set[str], set[str]]] = []
    for fn_all in ("sonny-regular.json", "sonny-hippers.json", "sonny-limited.json", "sonny-vintage.json", "sonny-archive.json"):
        raw = files[fn_all] if fn_all in files else json.loads((PUBLIC_DATA_DIR / fn_all).read_text(encoding="utf-8"))
        for k, v in raw.items():
            if k.lower().endswith("collections") and isinstance(v, list):
                for c in v:
                    cn = c["name"].replace("Sonny Angel · ", "")
                    all_existing_ser.append((cn, norm_ser(cn), set(re.findall(r"20\d\d", cn))))

    arch = files["sonny-archive.json"]
    arch_col_ids = {c["id"] for c in arch["specialCollections"]}
    arch_by_id = {it["id"]: it for it in arch["specialItems"]}
    spec_av_names = {s[0] for s in NEW_SERIES_SPECS}

    extra_cols = 0
    extra_items = 0
    for av_ser, av_list in sorted(av_by_ser.items()):
        if av_ser in SKIP_SERIES or av_ser in spec_av_names or not av_list:
            continue
        col_id = f"sonny-spc-av-{slugify(av_ser)}"
        # Skip if already matched by an existing TrinketShelf series (unless it's our own av-synced col)
        if col_id not in arch_col_ids:
            at = norm_ser(av_ser)
            ay = set(re.findall(r"20\d\d", av_ser))
            already = False
            for _, ct, cy in all_existing_ser:
                if ay and cy and not (ay & cy):
                    continue
                if at and ct and len(at & ct) / len(at | ct) >= 0.50:
                    already = True
                    break
            if already:
                continue

        ser_items_to_add = []
        seen_names: dict[str, int] = defaultdict(int)
        for av_it in av_list:
            raw_name = (av_it.get("name") or "").strip()
            if not raw_name:
                continue
            seen_names[raw_name.lower()] += 1
            n_seen = seen_names[raw_name.lower()]
            disp_name = raw_name if n_seen == 1 else f"{raw_name} ({n_seen})"
            iid = f"{col_id}-{slugify(disp_name)}"
            if iid in arch_by_id:
                maybe_upgrade_existing(arch_by_id[iid], av_it)
                continue
            out_img = PUBLIC_IMG_DIR / f"{iid}.webp"
            src_img_url = download_av_image(av_it, imgmap, manual_overrides, out_img)
            if not src_img_url:
                continue
            rarity = infer_rarity(disp_name, av_it, n_seen > 1)
            ser_items_to_add.append({
                "id": iid,
                "collectionId": col_id,
                "name": disp_name,
                "series": av_ser,
                "rarity": rarity,
                "image": f"/images/{iid}.webp",
                "sourceUrl": f"{AV_ORIGIN}/",
                "imageSourceUrl": src_img_url,
                "priceSourceUrl": TOYSEZ_FALLBACK,
            })

        if not ser_items_to_add and col_id not in arch_col_ids:
            continue

        if col_id not in arch_col_ids:
            m_yr = re.search(r"(20\d\d)", av_ser)
            col_obj: dict[str, str] = {
                "id": col_id,
                "name": f"Sonny Angel · {av_ser}",
                "subtitle": f"Sonny Angel Archive · {av_ser}",
                "maker": "Dreams Inc.",
                "accent": "#C97B63",
                "accentSoft": "#FAF0EC",
                "accentText": "#874532",
                "emoji": "✨",
            }
            if m_yr:
                col_obj["releaseDate"] = m_yr.group(1)
            arch["specialCollections"].append(col_obj)
            arch_col_ids.add(col_id)
            extra_cols += 1

        for new_it in ser_items_to_add:
            arch["specialItems"].append(new_it)
            arch_by_id[new_it["id"]] = new_it
            extra_items += 1
        if ser_items_to_add:
            print(f"  [ARCHIVE ] {av_ser}: +{len(ser_items_to_add)} items")

    for fn, data in files.items():
        (PUBLIC_DATA_DIR / fn).write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    print(f"\nDone: backfilled {backfilled}, added {added_cols} curated ({added_items} figs) + {extra_cols} archive ({extra_items} figs); upgraded {upgraded_overrides} images to website manual overrides.")


if __name__ == "__main__":
    main()
