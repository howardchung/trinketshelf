#!/usr/bin/env python3
"""Unified, reproducible Sonny Angel catalog & image fetcher for TrinketShelf.

Reproduces the complete Sonny Angel dataset (`public/data/sonny-angel.json`,
231 series / 1,594 figures, 100% real WebP photos) from two primary sources:

  1. Official Sonny Angel site (`sonnyangel.com`):
     Regular, Gift, Hippers, Limited, Unrefined (~2018/~2019), Artist Collection,
     and Special / Others sections.
  2. Angel Vault Tracker (`angelvaulttracker.com`):
     `app/data/sonnies.js`, `app/data/sonny_image_map.js`, and
     `app/data/manual_overrides.js` (matching the exact artwork priority displayed
     on angelvaulttracker.com: manual_overrides.artPath -> sonny_image_map ->
     20th Anniversary Book page crop, with >=4% ink validation).

Idempotent & additive:
  - Preserves existing item IDs so user collection tracking state is never broken.
  - Backfills missing Secret/Robby/Lucky figures in matched series.
  - Syncs all curated vintage/limited/variant series and remaining public archive
    series (excluding internal QA queues & Angel Vault `excludeFromCatalog` items).
  - Upgrades non-official images to Angel Vault Tracker PNGs when available.
  - Enforces curated removals of known non-existent/misplaced figures.

Usage:
  python3 scripts/fetch_sonny_angel.py                 # Full reproducible sync
  python3 scripts/fetch_sonny_angel.py --refresh-images # Re-download local WebPs
  python3 scripts/fetch_sonny_angel.py --dry-run       # Preview without writing
"""

from __future__ import annotations

import argparse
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

from common import (
    IMAGES_DIR,
    PROJECT_ROOT,
    download_and_normalize_image,
    fetch_shopify_products,
    fetch_store_prices,
    is_existing_series,
    refresh_shelf_prices,
    series_tokens,
)

PUBLIC_DATA_DIR = PROJECT_ROOT / "public" / "data"
PUBLIC_IMG_DIR = PROJECT_ROOT / "public" / "images"

AV_ORIGIN = "https://angelvaulttracker.com"
AV_SONNIES_URL = f"{AV_ORIGIN}/app/data/sonnies.js"
AV_IMGMAP_URL = f"{AV_ORIGIN}/app/data/sonny_image_map.js"
AV_MANUAL_URL = f"{AV_ORIGIN}/app/data/manual_overrides.js"
TOYSEZ_FALLBACK = "https://toysez.com/collections/sonny-angel"

SONNY_DATA_FILE = PUBLIC_DATA_DIR / "sonny-angel.json"

# Known misplaced / non-existent entries to keep removed reproducibly
REMOVED_ITEM_IDS = {
    "sonny-birthday-gift-robby",
    "sonny-vin-easter-series-2016-egg-hat-secret",
    "sonny-vin-halloween-series-2012-glow-in-the-dark-vampire",
    "sonny-unr-sweets-series-2018-robby",
}

CTX = ssl.create_default_context()
HEADERS = {"User-Agent": "Mozilla/5.0"}

# Curated Angel Vault series specs:
# (av_series_name, sonny_category, collection_id, display_name, release_date, accent, accent_soft, accent_text, emoji)
NEW_SERIES_SPECS: list[tuple[str, str, str, str, str, str, str, str, str]] = [
    # --- Early Holiday Vintage ---
    ("Christmas Series 2006", "vintage", "sonny-vin-christmas-series-2006", "Sonny Angel · Christmas Series (2006)", "2006-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Series 2007", "vintage", "sonny-vin-christmas-series-2007", "Sonny Angel · Christmas Series (2007)", "2007-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Series 2008", "vintage", "sonny-vin-christmas-series-2008", "Sonny Angel · Christmas Series (2008)", "2008-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Series 2009", "vintage", "sonny-vin-christmas-series-2009", "Sonny Angel · Christmas Series (2009)", "2009-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Series 2010", "vintage", "sonny-vin-christmas-series-2010", "Sonny Angel · Christmas Series (2010)", "2010-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Ornament Series 2014", "vintage", "sonny-vin-christmas-ornament-series-2014", "Sonny Angel · Christmas Ornament Series (2014)", "2014-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Ornament Laduree Patisseries Collection", "vintage", "sonny-vin-christmas-ornament-laduree-2015", "Sonny Angel · Christmas Ornament Ladurée (2015)", "2015-10", "#D16B8A", "#FDEEF3", "#8E3150", "🎀"),
    ("Halloween Series 2007", "vintage", "sonny-vin-halloween-series-2007", "Sonny Angel · Halloween Series (2007)", "2007-09", "#D97724", "#FEF2E6", "#8F470E", "🎃"),
    ("Easter Series 2012", "vintage", "sonny-vin-easter-series-2012", "Sonny Angel · Easter Series (2012)", "2012-03", "#7FA858", "#F1F7EB", "#4B6B2E", "🐣"),
    ("Easter Series 2014", "vintage", "sonny-vin-easter-series-2014", "Sonny Angel · Easter Series (2014)", "2014-03", "#7FA858", "#F1F7EB", "#4B6B2E", "🐣"),
    ("Valentine's Day Series 2009", "vintage", "sonny-vin-valentines-day-2009", "Sonny Angel · Valentine's Day Series (2009)", "2009-01", "#E05A7A", "#FDECEF", "#962945", "💝"),
    ("Valentine's Day Series 2013/ Chocolate Series", "vintage", "sonny-vin-valentines-day-2013", "Sonny Angel · Valentine's Day / Chocolate (2013)", "2013-01", "#8C5239", "#F6ECE8", "#5A301F", "🍫"),
    ("Valentine's Day Series 2015", "vintage", "sonny-vin-valentines-day-2015", "Sonny Angel · Valentine's Day Series (2015)", "2015-01", "#E05A7A", "#FDECEF", "#962945", "💝"),
    # --- Anniversary & Major Limited Sets ---
    ("11th Anniversary Series", "limited", "sonny-lim-11th-anniversary", "Sonny Angel · 11th Anniversary Series", "2015-05", "#E86A7D", "#FDECEF", "#A83247", "🎂"),
    ("12th Anniversary Series", "limited", "sonny-lim-12th-anniversary", "Sonny Angel · 12th Anniversary Series", "2016-05", "#E86A7D", "#FDECEF", "#A83247", "🎂"),
    ("15th Anniversary Robby Angel", "limited", "sonny-lim-15th-anniversary-robby", "Sonny Angel · 15th Anniversary Robby Angel", "2019-05", "#E86A7D", "#FDECEF", "#A83247", "🎉"),
    ("Crown Series", "limited", "sonny-lim-crown-series", "Sonny Angel · Crown Series", "2012-05", "#D49B38", "#FDF6E7", "#8A6015", "👑"),
    ("T-Shirt Series", "limited", "sonny-lim-t-shirt-series", "Sonny Angel · T-Shirt Series", "2014-05", "#5B8EC9", "#ECF3FA", "#2D598A", "👕"),
    ("T-shirt Series 1300K Version", "limited", "sonny-lim-t-shirt-series-1300k-version", "Sonny Angel · T-Shirt Series 1300K Version", "2014-05", "#5B8EC9", "#ECF3FA", "#2D598A", "👕"),
    ("Chinoiserie Series", "limited", "sonny-lim-chinoiserie-series", "Sonny Angel · Chinoiserie Series", "2018-01", "#C64545", "#FDECEC", "#8F2222", "🏮"),
    ("Beach Series - Hawaii Version -", "limited", "sonny-lim-beach-hawaii-version", "Sonny Angel · Beach Series - Hawaii Version", "2013-07", "#3D9BB5", "#E8F6FA", "#1F6478", "🌺"),
    ("Summer Series Huntington Beach Version 2014", "limited", "sonny-lim-summer-huntington-beach-2014", "Sonny Angel · Summer Huntington Beach (2014)", "2014-07", "#3D9BB5", "#E8F6FA", "#1F6478", "🏄"),
    ("Sonny Angel Cafe Series", "limited", "sonny-lim-sonny-angel-cafe", "Sonny Angel · Sonny Angel Cafe Series", "2014-04", "#9E6B47", "#F7EFEA", "#633F26", "☕"),
    ("Strong Current Series", "limited", "sonny-lim-strong-current", "Sonny Angel · Strong Current Series", "2013-07", "#3D9BB5", "#E8F6FA", "#1F6478", "🌊"),
    ("H Family Series", "limited", "sonny-lim-h-family", "Sonny Angel · H Family Series", "2017-01", "#E86A7D", "#FDECEF", "#A83247", "🏠"),
    ("Chinese Festival", "limited", "sonny-lim-chinese-festival", "Sonny Angel · Chinese Festival", "2019-01", "#C64545", "#FDECEC", "#8F2222", "🧧"),
    ("Lucky Meow Meow Series", "limited", "sonny-lim-lucky-meow-meow", "Sonny Angel · Lucky Meow Meow Series", "2019-08", "#E07A5F", "#FDEFE9", "#94422B", "🐱"),
    ("Happy New Year Series 2021", "limited", "sonny-lim-happy-new-year-2021", "Sonny Angel · Happy New Year (2021)", "2020-12", "#C64545", "#FDECEC", "#8F2222", "🎍"),
    ("Happy New Year Series 2023", "limited", "sonny-lim-happy-new-year-2023", "Sonny Angel · Happy New Year (2023)", "2022-12", "#C64545", "#FDECEC", "#8F2222", "🎍"),
    ("Animal Series Ver. 1 Special Color", "limited", "sonny-lim-animal-series-ver-1-special-color", "Sonny Angel · Animal Series ver.1 Special Color", "2007-05", "#E86A7D", "#FDECEF", "#A83247", "🌈"),
    ("Animal Series Ver. 2 Special Color", "limited", "sonny-lim-animal-series-ver-2-special-color", "Sonny Angel · Animal Series ver.2 Special Color", "2007-05", "#E86A7D", "#FDECEF", "#A83247", "🌈"),
    # --- Special / Archive Variant Series ---
    ("Bobbing Head Limited Color Ver.", "special", "sonny-spc-av-bobbing-head-limited-color-ver", "Sonny Angel · Bobbing Head Limited Color Ver.", "2008", "#C97B63", "#FAF0EC", "#874532", "✨"),
    ("Bobbing Head Vivid Color Ver.", "special", "sonny-spc-av-bobbing-head-vivid-color-ver", "Sonny Angel · Bobbing Head Vivid Color Ver.", "2008", "#C97B63", "#FAF0EC", "#874532", "✨"),
    ("Bobbing Head Series 2", "special", "sonny-spc-av-bobbing-head-series-2", "Sonny Angel · Bobbing Head Series 2", "2008", "#C97B63", "#FAF0EC", "#874532", "✨"),
    ("Francfranc Christmas Series 2007", "special", "sonny-spc-av-francfranc-christmas-series-2007", "Sonny Angel · Francfranc Christmas Series 2007", "2007-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("Christmas Series 2008 Sample", "special", "sonny-spc-av-christmas-series-2008-sample", "Sonny Angel · Christmas Series 2008 Sample", "2008-11", "#C64545", "#FDECEC", "#8F2222", "🎄"),
    ("NYLON 15th Anniversary Series", "special", "sonny-spc-av-nylon-15th-anniversary-series", "Sonny Angel · NYLON 15th Anniversary Series", "2019", "#C97B63", "#FAF0EC", "#874532", "✨"),
    ("Decoppin Animal Series Ver. 1", "special", "sonny-spc-av-decoppin-animal-series-ver-1", "Sonny Angel · Decoppin Animal Series Ver. 1", "2006", "#E86A7D", "#FDECEF", "#A83247", "🐾"),
]

# Backfill specific missing secret/lucky figures in matched series:
# (collection_id, series_label, av_series_name, [(av_name_match, disp_name, rarity), ...])
BACKFILL_SPECS: list[tuple[str, str, str, list[tuple[str, str, str]]]] = [
    ("sonny-lim-japanese-good-luck-2021", "Japanese Good Luck(2021)", "Japanese Good Luck(2021)", [
        ("Lucky Daruma Victory", "Lucky Daruma Victory", "Lucky"),
        ("Lucky Daruma Great Blessing", "Lucky Daruma Great Blessing", "Lucky"),
        ("Lucky Daruma Love", "Lucky Daruma Love", "Lucky"),
        ("Lucky Daruma Good Luck", "Lucky Daruma Good Luck", "Lucky"),
    ]),
    ("sonny-lim-gifts-of-love-2024", "Gifts of Love(2024)", "Gifts of Love Series", [
        ("Love Red Rabbit", "Love Red Rabbit", "Secret"),
        ("Love Pink Rabbit", "Love Pink Rabbit", "Secret"),
    ]),
    ("sonny-lim-christmas-ornament-2022", "Christmas Ornament(2022)", "Sonny Angel Christmas Ornament(2022)", [
        ("Blue Bear", "Blue Bear (Secret)", "Secret"),
        ("Rabbit", "Rabbit (Secret)", "Secret"),
    ]),
    ("sonny-lim-winter-wonderland-2023", "Winter Wonderland(2023)", "Winter Wonderland Series", [
        ("Snow Fairy Lop Ear Rabbit", "Snow Fairy Lop Ear Rabbit", "Secret"),
        ("Snow Fairy Mouse", "Snow Fairy Mouse", "Secret"),
    ]),
    ("sonny-vin-easter-series-2016", "Easter Series (2016)", "Easter Series 2016", [
        ("Easter Egg", "Easter Egg (Secret)", "Secret"),
    ]),
    ("sonny-lim-advent-calendar-2025", "Advent Calendar(2025)", "Advent Calendar(2025)", [
        ("Red Bear", "Red Bear (Secret)", "Secret"),
        ("Red Robby Angel", "Red Robby Angel", "Secret"),
    ]),
    ("sonny-lim-new-year-card", "New Year Card", "Dreams Inc. New Year Card Figures", [
        ("Uribou 2019", "Uribou 2019", "Special"),
        ("Mouse 2020", "Mouse 2020", "Special"),
        ("Cow 2021", "Cow 2021", "Special"),
        ("Tiger 2022", "Tiger 2022", "Special"),
        ("Robby 2023", "Robby 2023", "Secret"),
        ("Dragon 2024", "Dragon 2024", "Special"),
    ]),
    ("sonny-lim-animal-series-ver-3-special-color", "Animal Series ver.3 Special Color", "Animal Series Ver. 3 Special Color", [
        ("Unicorn", "Unicorn (Secret)", "Secret"),
    ]),
    ("sonny-birthday-bear", "Birthday Bear", "Birthday Gift -Bear-", [
        ("Aurora Robby Angel", "Aurora Robby Angel", "Secret"),
    ]),
    ("sonny-vin-valentine-s-chocolate-2016", "Valentine's Chocolate (2016)", "Chocolate Series 2016", [
        ("Orange Chocolate", "Orange Chocolate (Secret)", "Secret"),
    ]),
    ("sonny-vin-christmas-series-2011", "Christmas Series (2011)", "Christmas Series 2011", [
        ("Cross Pendant", "Cross Pendant", "Special"),
    ]),
    ("sonny-vin-christmas-series-2012", "Christmas Series (2012)", "Christmas Series 2012", [
        ("Reindeer", "Reindeer (Secret)", "Secret"),
    ]),
    ("sonny-vin-christmas-series-2013", "Christmas Series (2013)", "Christmas Series 2013", [
        ("Reindeer", "Reindeer (Secret)", "Secret"),
    ]),
    ("sonny-vin-christmas-series-2015", "Christmas Series (2015)", "Christmas Series 2015", [
        ("Santa Claus", "Santa Claus (Secret)", "Secret"),
    ]),
    ("sonny-lim-christmas-series-2016", "Christmas Series 2016", "Christmas Series 2016", [
        ("Reindeer", "Reindeer (Secret)", "Secret"),
    ]),
    ("sonny-lim-christmas-series-2017", "Christmas Series 2017", "Christmas Series 2017", [
        ("Reindeer Plushie", "Reindeer Plushie (Secret)", "Secret"),
    ]),
    ("sonny-lim-christmas-series-2018", "Christmas Series 2018", "Christmas Series 2018", [
        ("Classic Reindeer", "Classic Reindeer (Secret)", "Secret"),
    ]),
    ("sonny-art-collaboration-with-cai", "Collaboration with Cai", "Collaboration with Kangyong Cai", [
        ("Brave as me Limited Color", "Brave as me Limited Color", "Secret"),
    ]),
    ("sonny-vin-halloween-series-2014", "Halloween Series (2014)", "Halloween Series 2014", [
        ("Witch", "Witch (Secret)", "Secret"),
    ]),
    ("sonny-vin-halloween-series-2015", "Halloween Series (2015)", "Halloween Series 2015", [
        ("Skeleton", "Skeleton (Secret)", "Secret"),
    ]),
    ("sonny-vin-halloween-series-2016", "Halloween Series (2016)", "Halloween Series 2016", [
        ("Pumpkin", "Pumpkin (Secret)", "Secret"),
    ]),
    ("sonny-vin-dreamy-halloween-2018", "Dreamy Halloween (2018)", "Halloween Series 2018", [
        ("Witch", "Pastel Witch (Secret)", "Secret"),
    ]),
    ("sonny-lim-ladur-e-p-tisserie-collection", "Ladurée Pâtisserie Collection", "Ladurée Pâtisserie Collection", [
        ("Mini Marie-Antoinette", "Mini Marie-Antoinette", "Secret"),
    ]),
    ("sonny-vin-easter-series-2018-egg-paint", "Easter Series (2018) · Egg Paint", "Easter Series", [
        ("Robhy Hot Angel", "Easter Robby Angel (2018)", "Secret"),
    ]),
]

# Skip Angel Vault internal QA queue & already-covered alias series during Part C auto-archive
SKIP_ARCHIVE_SERIES = {
    "Page 39 Review Queue",
    "Cactus Series", "Creatures Series", "Harvest Series", "NewYork Series",
    "Chocolate Series 2016", "Dreams Inc. New Year Card Figures", "Marguerite",
    "Unrefined Flower Series", "Unrefined Fruit Series", "Unrefined Marine Series",
    "Unrefined Vegetable Series", "Easter Series", "Halloween Series 2021 Additional Secret",
    "Christmas Ornament Laduree Patisseries Collection",
}

# Explicit series mapping for upgrading non-official images to Angel Vault PNGs
EXPLICIT_AV_SERIES_MAP = {
    "sonny-vin-christmas-series-2014": "Christmas Series 2014",
    "sonny-vin-easter-series-2016": "Easter Series 2016",
    "sonny-vin-easter-series-2017": "Easter Series 2017",
    "sonny-vin-easter-series-2018-egg-paint": "Easter Series 2018",
    "sonny-vin-halloween-series-2014": "Halloween Series 2014",
    "sonny-vin-halloween-series-2015": "Halloween Series 2015",
    "sonny-vin-halloween-series-2016": "Halloween Series 2016",
    "sonny-vin-dreamy-halloween-2018": "Halloween Series 2018",
    "sonny-vin-valentine-s-chocolate-2016": "Chocolate Series 2016",
    "sonny-birthday-bear": "Birthday Gift Bear (2021)",
    "sonny-birthday-gift": "Birthday Gift",
    "sonny-animal-1": "Animal Series Ver. 1",
    "sonny-animal-2": "Animal Series Ver. 2",
    "sonny-animal-3": "Animal Series Ver. 3",
    "sonny-animal-4": "Animal Series Ver. 4",
    "sonny-flower": "Flower Series",
    "sonny-fruit": "Fruit Series",
    "sonny-marine": "Marine Series",
    "sonny-sweets": "Sweets Series",
    "sonny-vegetable": "Vegetable Series",
    "sonny-hip-animal-2021": "Hippers Animal Series (2021)",
    "sonny-hip-harvest-2022": "Hippers Harvest Series (2022)",
    "sonny-hip-dreaming-2022": "Hippers Dreaming Series (2022)",
    "sonny-hip-looking-back-2024": "Hippers Looking Back Series (2024)",
    "sonny-hip-mofusand-2024": "HIPPERS mofusand",
    "sonny-lim-cactus-series-2020": "Cactus Series",
    "sonny-lim-creatures-series-2022": "Creatures Series",
    "sonny-lim-harvest-series-2021": "Harvest Series",
    "sonny-lim-new-york-series": "NewYork Series",
    "sonny-lim-circus-series": "Circus Series",
    "sonny-lim-enjoy-the-moment-2022": "Enjoy the Moment (2022)",
    "sonny-lim-cat-christmas-series": "Cat Christmas Series (2026)",
    "sonny-lim-summer-vacation-series-sun-kissed-style": "Summer Vacation Series: Sun Kissed Style (2026)",
    "sonny-unr-animal-series-1-2018": "Unrefined Animal Series Ver. 1",
    "sonny-unr-animal-series-2-2018": "Unrefined Animal Series Ver. 2",
    "sonny-unr-animal-series-3-2018": "Unrefined Animal Series Ver. 3",
    "sonny-unr-animal-series-4-2018": "Unrefined Animal Series Ver. 4",
    "sonny-unr-flower-series-2019": "Unrefined Flower Series",
    "sonny-unr-fruit-series-2019": "Unrefined Fruit Series",
    "sonny-unr-marine-series-2019": "Unrefined Marine Series",
    "sonny-unr-vegetable-series-2019": "Unrefined Vegetable Series",
}

# Explicit item-ID -> Angel Vault item-ID mapping for non-official images whose
# local names/variants differ from Angel Vault (e.g. generic "Secret" labels,
# Sprout/Seed Leaf, Chef/Patissier, Cactus Lucky pink variants, multi-secret sets)
EXPLICIT_AV_ITEM_MAP: dict[str, str] = {
    "sonny-animal-2-kappa": "page-11-13-kappa",
    "sonny-animal-4-dragon": "page-13-13-dragon",
    "sonny-fruit-sprout": "page-105-13-seed-leaf",
    "sonny-sweets-chef": "page-17-13-patissier",
    "sonny-hip-looking-back-2024-secret": "page-25-11-chipmunk",
    "sonny-hip-harvest-2022-secret": "page-27-13-seed-leaf",
    "sonny-lim-cat-christmas-series-secret": "page-106-07-silver-tabby",
    "sonny-lim-summer-vacation-series-sun-kissed-style-secret": "page-108-07-unicorn",
    "sonny-lim-strawberry-love-series-secret": "page-96-07-strawberry-jam",
    "sonny-lim-pumpkin-patch-series-secret": "page-100-07-ghost",
    "sonny-lim-dinosaur-2024-secret": "page-52-11-dino-hatchling",
    "sonny-lim-enjoy-the-moment-2022-secret": "page-59-10-friendship-work-with-sonny-angel",
    "sonny-lim-creatures-series-2022-secret": "page-69-13-peanut",
    "sonny-lim-harvest-series-2021-secret": "page-51-09-happiness",
    "sonny-lim-halloween-series-2021-secret": "page-41-07-rabbit-pumpkin-orange",
    "sonny-lim-halloween-series-2021-secret-purple": "page-41-08-rabbit-pumpkin-purple",
    "sonny-lim-halloween-series-2021-secret-green": "page-41-09-rabbit-pumpkin-green",
    "sonny-lim-halloween-series-2021-secret-pink": "page-41-14-rabbit-pumpkin-pink",
    "sonny-lim-halloween-series-2021-robby": "page-41-10-pumpkin-pants-robby-angel-orange",
    "sonny-lim-halloween-series-2021-robby-purple": "page-41-11-pumpkin-pants-robby-angel-purple",
    "sonny-lim-halloween-series-2021-robby-green": "page-41-12-pumpkin-pants-robby-angel-green",
    "sonny-lim-halloween-series-2021-robby-pink": "page-41-13-pumpkin-pants-robby-angel-pink",
    "sonny-lim-in-wonderland-series-2020-secret": "page-55-07-humpty-dumpty",
    "sonny-lim-cactus-series-2020-secret": "page-46-13-mexican-cactus",
    "sonny-lim-cactus-series-2020-robby": "page-46-18-cactus-robby-angel",
    "sonny-lim-cactus-series-2020-lucky-monkey": "page-46-15-pink-monkey",
    "sonny-lim-cactus-series-2020-lucky-mouse": "page-46-16-pink-mouse",
    "sonny-lim-cactus-series-2020-lucky-parrot": "page-46-17-pink-parrot",
    "sonny-lim-cactus-series-2020-lucky-rabbit": "page-46-14-pink-rabbit",
    "sonny-lim-valentine-series-2020-secret": "page-37-13-chocolate-toy-poodle",
    "sonny-lim-christmas-series-2019-secret": "page-31-20-wool-snowman",
    "sonny-lim-new-york-series-secret": "page-62-13-ny-bull",
    "sonny-lim-new-york-series-robby": "page-62-14-big-apple-robby-angel",
    "sonny-lim-circus-series-secret": "page-53-15-silk-hat-rabbit",
    "sonny-lim-valentine-s-day-series-2017-secret": "page-38-13-sweet-kitty",
    "sonny-lim-summer-vacation-series-2017-secret": "page-49-11-white-swimwear",
    "sonny-lim-summer-series-2018-secret": "page-48-11-sailor",
    "sonny-lim-christmas-series-2016-secret": "page-33-05-santa-claus",
    "sonny-lim-christmas-series-2017-secret": "page-31-26-wood-doll-santa",
    "sonny-lim-christmas-series-2018-secret": "page-31-13-classic-santa",
    "sonny-lim-christmas-presents-from-2020-robby": "page-31-08-angel-robby-angel",
    "sonny-vin-halloween-series-2015-glow-in-the-dark-vampire": "page-42-19-vampire",
    "sonny-vin-easter-series-2017-easter-clover": "page-40-27-clover-field-2017",
    "sonny-vin-easter-series-2017-easter-egg": "page-40-25-egg-bonnet-2017",
    "sonny-vin-easter-series-2018-egg-paint-easter-bunny": "page-39-08-easter-bunny",
    "sonny-vin-easter-series-2018-egg-paint-easter-lamb": "page-39-11-easter-lamb",
    "sonny-vin-easter-series-2018-egg-paint-hatched-egg": "page-39-22-hatched-egg",
    "sonny-vin-easter-series-2018-egg-paint-easter-bunny-secret": "page-39-21-easter-bunny",
    "sonny-vin-easter-series-2018-egg-paint-easter-egg-secret": "page-39-09-hoiched-eada",
}

YEAR_RE = re.compile(r"\b((?:19|20)\d\d)\b")

SONNY_KNOWN_YEARS: dict[str, str] = {
    # Regular (Refined 2018+)
    "sonny-animal-1": "2018",
    "sonny-animal-2": "2018",
    "sonny-animal-3": "2018",
    "sonny-animal-4": "2018",
    "sonny-sweets": "2018",
    "sonny-fruit": "2018",
    "sonny-vegetable": "2018",
    "sonny-marine": "2018",
    "sonny-flower": "2018",
    "sonny-birthday-gift": "2018",
    "sonny-birthday-bear": "2021",
    "sonny-flower-gift": "2022",
    "sonny-gift-wrapped": "2020",
    "sonny-snack": "2025-07",
    # Hippers
    "sonny-hip-animal": "2021",
    "sonny-hip-harvest": "2022",
    "sonny-hip-dreaming": "2023",
    "sonny-hip-looking-back": "2024",
    "sonny-hip-cherry-blossom": "2025",
    # Limited without year in title
    "sonny-lim-cat-christmas-series": "2026-11",
    "sonny-lim-summer-vacation-series-sun-kissed-style": "2026-06",
    "sonny-lim-strawberry-love-series": "2026-02",
    "sonny-lim-cherry-blossom-series-hanami-edition": "2025-03",
    "sonny-lim-cherry-blossom-series": "2019-03",
    "sonny-lim-santas-little-helper-series": "2025-11",
    "sonny-lim-santa-s-little-helper-series": "2025-11",
    "sonny-lim-pumpkin-patch-series": "2025-10",
    "sonny-lim-snack-series": "2025-07",
    "sonny-lim-rainy-day-series": "2025-05",
    "sonny-lim-i-love-rainy-day-series": "2025-05",
    "sonny-lim-kiss-kiss-series": "2025-01",
    "sonny-lim-dog-time-series": "2024-09",
    "sonny-lim-dinosaur-series": "2024-07",
    "sonny-lim-candy-store-series": "2023-11",
    "sonny-lim-cat-life-series": "2023-06",
    "sonny-lim-home-sweet-home-series": "2024-03",
    "sonny-lim-gol-series": "2024-01",
    "sonny-lim-gifts-of-love-series": "2024-01",
    "sonny-lim-winter-wonderland-series": "2023-11",
    "sonny-lim-bugs-world-series": "2022-05",
    "sonny-lim-creatures-series": "2022-09",
    "sonny-lim-enjoy-the-moment-series": "2022-07",
    "sonny-lim-space-adventure-series": "2020-07",
    "sonny-lim-wonderland-series": "2020-09",
    "sonny-lim-cactus-series": "2020-05",
    "sonny-lim-circus-series": "2019-10",
    "sonny-lim-seoul-series": "2021",
    "sonny-lim-new-york-series": "2019",
    "sonny-lim-jeju-series": "2020",
    "sonny-lim-okinawa-series": "2020",
    "sonny-lim-sky-color-series": "2017",
    "sonny-lim-15th-anniversary-cake": "2019",
    "sonny-lim-new-year-card": "2016",
    "sonny-lim-ladur-e-p-tisserie-collection": "2014",
    "sonny-lim-animal-series-ver-3-special-color": "2011",
    # Artist Collection
    "sonny-art-keme-life-everything-have-souls": "2021",
    "sonny-art-jimmy-liao-a-garden-in-my-heart": "2020",
    "sonny-art-angel-in-the-bird-garden": "2020",
    "sonny-art-collaboration-with-cai": "2019",
    "sonny-art-painted-by-robby": "2019",
    "sonny-art-my-sweet-honey": "2018",
    "sonny-art-joyful-garden": "2017",
    "sonny-art-halloween-pumpkin": "2017",
    "sonny-art-lucky-galo": "2017",
    "sonny-art-nippon-asagao": "2016",
    "sonny-art-my-happy-snack": "2015",
    "sonny-art-halloween-night": "2015",
    "sonny-art-tropical-marine": "2015",
    "sonny-art-happiness-snow": "2014",
    "sonny-art-marguerite": "2014",
    "sonny-art-birthday-ribbon": "2014",
    "sonny-art-heart-chocolate": "2014",
    "sonny-art-kiss-mark-leopard": "2013",
    # Special
    "sonny-spc-plush-collection-cuddly-rabbit": "2024",
    "sonny-spc-it-s-bananas": "2023",
    "sonny-spc-plush-collection-cuddly-bear": "2024",
    "sonny-spc-pet-treats": "2024",
    "sonny-spc-summer-island-holiday": "2021",
    "sonny-spc-bobbing-head": "2018",
    "sonny-spc-sky-color-series": "2017",
    "sonny-spc-snow-globe-ladur-e-p-tisserie-collection": "2014",
    "sonny-spc-bobbing-head-series-1": "2017",
    "sonny-spc-bobbing-head-butterfly": "2017",
}

STOP_TOKENS = {
    "sonny", "angel", "series", "edition", "collection", "mini", "figure",
    "the", "of", "in", "ver", "version", "and", "special",
}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def ser_toks(s: str) -> set[str]:
    return set(re.sub(r"[^a-z0-9]+", " ", s.lower()).split()) - STOP_TOKENS


def name_toks(s: str) -> set[str]:
    s = re.sub(r"\([^)]*\)", "", s).lower()
    return set(re.sub(r"[^a-z0-9]+", " ", s).split()) - {
        "sonny", "angel", "secret", "lucky", "unrefined", "the", "of", "in", "and",
    }


def fetch_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15, context=CTX) as resp:
        return resp.read()


def fetch_js_json(url: str):
    txt = fetch_bytes(url).decode("utf-8")
    return json.loads(txt.split("=", 1)[1].strip().rstrip(";"))


def fetch_manual_overrides() -> dict[str, dict]:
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
    px = rgba.get_flattened_data() if hasattr(rgba, "get_flattened_data") else rgba.getdata()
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
    return f"{AV_ORIGIN}/{urllib.parse.quote(art_path.lstrip('./'), safe='/')}"


def save_webp_from_url(url: str, out_path: Path, dry_run: bool = False) -> bool:
    im = Image.open(io.BytesIO(fetch_bytes(url))).convert("RGBA")
    if ink_ratio(im) < 4.0:
        return False
    if not dry_run:
        im.thumbnail((480, 480), Image.Resampling.LANCZOS)
        im.save(out_path, "WEBP", quality=86)
    return True


def download_av_image(
    av_item: dict,
    imgmap: dict,
    manual_overrides: dict[str, dict],
    out_path: Path,
    dry_run: bool = False,
) -> str | None:
    """Download the exact artwork shown on angelvaulttracker.com."""
    av_id = av_item["id"]

    # 1. Website manual override artwork (highest priority)
    manual_url = resolve_manual_art_url(av_id, manual_overrides)
    if manual_url:
        try:
            if save_webp_from_url(manual_url, out_path, dry_run=dry_run):
                return manual_url
        except Exception:
            pass

    # 2. Standalone PNG library
    if av_id in imgmap and imgmap[av_id].get("path"):
        rel = imgmap[av_id]["path"].lstrip("./")
        url = f"{AV_ORIGIN}/{urllib.parse.quote(rel, safe='/')}"
        try:
            if save_webp_from_url(url, out_path, dry_run=dry_run):
                return url
        except Exception:
            pass

    # 3. 20th Anniversary Book page crop fallback
    img_meta = av_item.get("image") or {}
    if isinstance(img_meta, dict) and img_meta.get("page"):
        try:
            pg, pg_url = get_book_page(img_meta["page"])
            pw, ph = pg.size
            x = int(img_meta.get("x", 0))
            y = int(img_meta.get("y", 0))
            crop = pg.crop((max(0, x), max(0, y), min(pw, x + 155), min(ph, y + 235)))
            if not dry_run:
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


# Already-covered / alias series to skip during Toysez new-set discovery
SKIP_TOYSEZ_SERIES = (
    "h family",
    "summer vacation",
    "valentine",
    "cherry blossom",
    "cat christmas",
    "strawberry love",
    "shu uemura",
    "makeup angel",
)


def discover_toysez_new_sets(data: dict, dry_run: bool = False) -> int:
    """Discover newly released Limited Sonny Angel series on Toysez."""
    existing_token_sets = [series_tokens(c.get("shortName") or c["name"]) for c in data["collections"]]
    used_ids = {it["id"] for it in data["items"]}
    prods = fetch_shopify_products("https://toysez.com/collections/sonny-angel/products.json?limit=250&page=1")
    grouped: dict[str, list[dict]] = {}
    for p in prods:
        t = p.get("title", "")
        tl = t.lower()
        if "complete set" in tl or "confirmed style" not in tl:
            continue
        m = re.match(r"^Sonny Angel\s+(.+?):\s+(.+?)(?:\s*\(.*\))?$", t, flags=re.I)
        if not m:
            continue
        series_raw = re.sub(r"\s*Blind Box\s*", " ", m.group(1), flags=re.I).strip()
        series_raw = re.sub(r"\s+", " ", series_raw)
        if any(skip in series_raw.lower() for skip in SKIP_TOYSEZ_SERIES):
            continue
        fig_name = m.group(2).strip()
        if not (p.get("images") or [{}])[0].get("src"):
            continue
        handle = p.get("handle", "")
        grouped.setdefault(series_raw, []).append({
            "name": fig_name,
            "img": p["images"][0]["src"],
            "source_url": f"https://toysez.com/products/{handle}" if handle else TOYSEZ_FALLBACK,
            "created_at": p.get("created_at", ""),
            "price": p["variants"][0].get("price") if p.get("variants") else None,
            "secret": "secret" in tl or "robby" in fig_name.lower(),
        })

    added = 0
    for series_name, figs in grouped.items():
        if len(figs) < 5 or is_existing_series(series_name, existing_token_sets):
            continue
        existing_token_sets.append(series_tokens(series_name))
        cid = f"sonny-lim-{slugify(series_name)}"
        data["collections"].insert(0, {
            "id": cid,
            "name": f"Sonny Angel · {series_name}",
            "shortName": series_name,
            "parentShelf": "sonny-angel",
            "sonnyCategory": "limited",
            "subtitle": f"Limited Series ({len(figs)} figures)",
            "releaseDate": (figs[0].get("created_at") or "")[:10] or None,
            "maker": "Dreams Inc.",
            "accent": "#E86A7D",
            "accentSoft": "#FDECEF",
            "accentText": "#A83247",
            "emoji": "✨",
        })
        for f in figs:
            iid = f"{cid}-{slugify(f['name'])}"
            if iid in used_ids:
                continue
            used_ids.add(iid)
            if not dry_run:
                try:
                    download_and_normalize_image(f["img"], IMAGES_DIR / f"{iid}.webp", overwrite=True)
                except Exception as exc:
                    print(f"  WARN Toysez {iid}: {exc}")
            data["items"].append({
                "id": iid,
                "collectionId": cid,
                "name": f["name"],
                "series": series_name,
                "rarity": "Secret" if f["secret"] else "Regular",
                "image": f"/images/{iid}.webp",
                "sourceUrl": f["source_url"],
                "imageSourceUrl": f["img"],
                **({"priceSourceUrl": f["source_url"]} if f["price"] else {}),
            })
            added += 1
    return added


def main() -> None:
    parser = argparse.ArgumentParser(description="Unified reproducible Sonny Angel catalog & image fetcher.")
    parser.add_argument("--refresh-images", action="store_true", help="Re-download missing/outdated local WebPs.")
    parser.add_argument("--skip-prices", action="store_true", help="Skip refreshing Sonny Angel market prices.")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files.")
    args = parser.parse_args()

    print("Stage 1: Syncing Angel Vault Tracker catalog, image map, and manual overrides...")
    av_items = fetch_js_json(AV_SONNIES_URL)
    imgmap = fetch_js_json(AV_IMGMAP_URL)
    manual_overrides = fetch_manual_overrides()
    print(f"  Loaded {len(av_items)} items, {len(imgmap)} image-map entries, {len(manual_overrides)} manual overrides")

    av_by_ser: dict[str, list[dict]] = defaultdict(list)
    for x in av_items:
        av_by_ser[x.get("series", "")].append(x)

    data: dict = json.loads(SONNY_DATA_FILE.read_text(encoding="utf-8"))
    cols_list: list[dict] = data["collections"]
    items_list: list[dict] = data["items"]
    existing_col_ids = {c["id"] for c in cols_list}
    existing_by_id = {it["id"]: it for it in items_list}

    upgraded_overrides = 0

    def maybe_upgrade_existing(existing_item: dict, av_it: dict) -> None:
        nonlocal upgraded_overrides
        manual_url = resolve_manual_art_url(av_it["id"], manual_overrides)
        if not manual_url or (existing_item.get("imageSourceUrl") == manual_url and not args.refresh_images):
            return
        out_img = PUBLIC_IMG_DIR / f"{existing_item['id']}.webp"
        try:
            if save_webp_from_url(manual_url, out_img, dry_run=args.dry_run):
                existing_item["image"] = f"/images/{existing_item['id']}.webp"
                existing_item["imageSourceUrl"] = manual_url
                upgraded_overrides += 1
        except Exception:
            pass

    # --- Part A: Backfill matched series ---
    backfilled = 0
    for col_id, ser_label, av_ser, targets in BACKFILL_SPECS:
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
            src_img_url = download_av_image(av_it, imgmap, manual_overrides, out_img, dry_run=args.dry_run)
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

    # --- Part B: Curated vintage, limited & variant series ---
    added_cols = 0
    added_items = 0
    for av_ser, sonny_cat, col_id, col_name, rel_date, accent, accent_soft, accent_text, emoji in NEW_SERIES_SPECS:
        av_list = av_by_ser.get(av_ser, [])
        if not av_list:
            continue

        if col_id not in existing_col_ids:
            cols_list.append({
                "id": col_id,
                "name": col_name,
                "sonnyCategory": sonny_cat,
                "subtitle": f"Sonny Angel · {av_ser}",
                "maker": "Dreams Inc.",
                "accent": accent,
                "accentSoft": accent_soft,
                "accentText": accent_text,
                "emoji": emoji,
                "releaseDate": rel_date,
            })
            existing_col_ids.add(col_id)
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
            src_img_url = download_av_image(av_it, imgmap, manual_overrides, out_img, dry_run=args.dry_run)
            if not src_img_url:
                continue
            new_obj = {
                "id": iid,
                "collectionId": col_id,
                "name": disp_name,
                "series": ser_short,
                "rarity": infer_rarity(disp_name, av_it, is_dup),
                "image": f"/images/{iid}.webp",
                "sourceUrl": f"{AV_ORIGIN}/",
                "imageSourceUrl": src_img_url,
                "priceSourceUrl": TOYSEZ_FALLBACK,
            }
            items_list.append(new_obj)
            existing_by_id[iid] = new_obj
            added_items += 1

    # --- Part C: Auto-sync remaining public Angel Vault archive series ---
    all_existing_ser: list[tuple[str, set[str], set[str]]] = []
    for c in cols_list:
        cn = c["name"].replace("Sonny Angel · ", "")
        all_existing_ser.append((cn, ser_toks(cn), set(re.findall(r"20\d\d", cn))))

    spec_av_names = {s[0] for s in NEW_SERIES_SPECS}

    extra_cols = 0
    extra_items = 0
    for av_ser, av_list in sorted(av_by_ser.items()):
        if av_ser in SKIP_ARCHIVE_SERIES or av_ser in spec_av_names or not av_list:
            continue
        col_id = f"sonny-spc-av-{slugify(av_ser)}"
        if col_id not in existing_col_ids:
            at = ser_toks(av_ser)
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
        seen_names = defaultdict(int)
        for av_it in av_list:
            if (manual_overrides.get(av_it["id"]) or {}).get("excludeFromCatalog"):
                continue
            raw_name = (av_it.get("name") or "").strip()
            if not raw_name:
                continue
            seen_names[raw_name.lower()] += 1
            n_seen = seen_names[raw_name.lower()]
            disp_name = raw_name if n_seen == 1 else f"{raw_name} ({n_seen})"
            iid = f"{col_id}-{slugify(disp_name)}"
            if iid in existing_by_id:
                maybe_upgrade_existing(existing_by_id[iid], av_it)
                continue
            out_img = PUBLIC_IMG_DIR / f"{iid}.webp"
            src_img_url = download_av_image(av_it, imgmap, manual_overrides, out_img, dry_run=args.dry_run)
            if not src_img_url:
                continue
            ser_items_to_add.append({
                "id": iid,
                "collectionId": col_id,
                "name": disp_name,
                "series": av_ser,
                "rarity": infer_rarity(disp_name, av_it, n_seen > 1),
                "image": f"/images/{iid}.webp",
                "sourceUrl": f"{AV_ORIGIN}/",
                "imageSourceUrl": src_img_url,
                "priceSourceUrl": TOYSEZ_FALLBACK,
            })

        if not ser_items_to_add and col_id not in existing_col_ids:
            continue

        if col_id not in existing_col_ids:
            m_yr = re.search(r"(20\d\d)", av_ser)
            col_obj: dict[str, str] = {
                "id": col_id,
                "name": f"Sonny Angel · {av_ser}",
                "sonnyCategory": "special",
                "subtitle": f"Sonny Angel Archive · {av_ser}",
                "maker": "Dreams Inc.",
                "accent": "#C97B63",
                "accentSoft": "#FAF0EC",
                "accentText": "#874532",
                "emoji": "✨",
            }
            if m_yr:
                col_obj["releaseDate"] = m_yr.group(1)
            cols_list.append(col_obj)
            existing_col_ids.add(col_id)
            extra_cols += 1

        for new_it in ser_items_to_add:
            items_list.append(new_it)
            existing_by_id[new_it["id"]] = new_it
            extra_items += 1

    # --- Part D: Discover newly released Limited series on Toysez ---
    toysez_added = discover_toysez_new_sets(data, dry_run=args.dry_run)

    # --- Stage 3: Upgrade remaining non-official images to Angel Vault PNGs + enforce curated removals ---
    print("\nStage 3: Upgrading non-official images & enforcing catalog hygiene...")
    av_records = []
    av_url_by_id: dict[str, str] = {}
    for x in av_items:
        ov = manual_overrides.get(x["id"]) or {}
        ser = ov.get("displaySeries") or ov.get("series") or x.get("series", "")
        if ov.get("excludeFromCatalog") or ser == "Page 39 Review Queue":
            continue
        url = resolve_manual_art_url(x["id"], manual_overrides)
        if not url and x["id"] in imgmap and imgmap[x["id"]].get("path"):
            url = f"{AV_ORIGIN}/{urllib.parse.quote(imgmap[x['id']]['path'].lstrip('./'), safe='/')}"
        if not url:
            continue
        av_url_by_id[x["id"]] = url
        nm = ov.get("name") or x.get("name", "")
        is_robby = "robby" in nm.lower() or bool(ov.get("isRobby"))
        is_sec = is_robby or bool(ov.get("isSecret")) or ("secret" in nm.lower())
        av_records.append({
            "series": ser,
            "ser_toks": ser_toks(ser),
            "ser_years": set(re.findall(r"20\d\d", ser)),
            "name_toks": name_toks(nm),
            "is_robby": is_robby,
            "is_sec": is_sec,
            "url": url,
        })

    switched_nonofficial = 0
    removed_cnt = 0
    repaired_imgs = 0

    # Ensure every collection has a releaseDate when known or inferable from its name/id
    for c in data["collections"]:
        if c.get("releaseDate"):
            continue
        cid = c["id"]
        if cid in SONNY_KNOWN_YEARS:
            c["releaseDate"] = SONNY_KNOWN_YEARS[cid]
        else:
            m = YEAR_RE.search(f"{c.get('name', '')} {c.get('subtitle', '')} {cid}")
            if m:
                c["releaseDate"] = m.group(1)

    # Enforce curated removals
    before_n = len(items_list)
    data["items"] = [it for it in items_list if it["id"] not in REMOVED_ITEM_IDS]
    removed_cnt = before_n - len(data["items"])

    for it in data["items"]:
        # Ensure canonical sourceUrl fallback if missing
        if not it.get("sourceUrl"):
            img_src = it.get("imageSourceUrl", "")
            cid = it["collectionId"]
            if "0561/4606/7644" in img_src:
                it["sourceUrl"] = TOYSEZ_FALLBACK
            elif "0866/2535/4046" in img_src:
                it["sourceUrl"] = "https://arttoyfamilia.com/collections/sonny-angel"
            elif cid.startswith("sonny-hip-"):
                it["sourceUrl"] = "https://www.sonnyangel.com/en/products/hippers/"
            elif cid.startswith("sonny-lim-"):
                it["sourceUrl"] = "https://www.sonnyangel.com/en/products/limited-series/"
            elif cid.startswith("sonny-art-"):
                it["sourceUrl"] = "https://www.sonnyangel.com/en/products/artist-collection/"
            else:
                it["sourceUrl"] = "https://www.sonnyangel.com/en/products/mini-figure/"

        src = it.get("imageSourceUrl") or ""
        img_path = PROJECT_ROOT / "public" / it["image"].lstrip("/")

        # Repair missing local image from imageSourceUrl if needed
        if (not img_path.is_file() or args.refresh_images) and src.startswith("http") and img_path.suffix == ".webp":
            try:
                if save_webp_from_url(src, img_path, dry_run=args.dry_run):
                    repaired_imgs += 1
            except Exception:
                pass

        # Enforce explicit Angel Vault item mappings (even if currently using a wrong AV URL)
        explicit_av_id = EXPLICIT_AV_ITEM_MAP.get(it["id"])
        if explicit_av_id and explicit_av_id in av_url_by_id:
            target_url = av_url_by_id[explicit_av_id]
            if src != target_url or args.refresh_images:
                try:
                    out_p = PUBLIC_IMG_DIR / f"{it['id']}.webp"
                    if save_webp_from_url(target_url, out_p, dry_run=args.dry_run):
                        it["image"] = f"/images/{it['id']}.webp"
                        it["imageSourceUrl"] = target_url
                        switched_nonofficial += 1
                        continue
                except Exception:
                    pass
            else:
                continue

        # Upgrade non-official / non-AV image to Angel Vault PNG if a match exists
        if "sonnyangel.com" in src or "angelvaulttracker.com" in src:
            continue
        cid = it["collectionId"]
        nm = it["name"]
        ser = it["series"]
        is_robby = "robby" in nm.lower()
        is_sec = is_robby or it["rarity"] == "Secret"
        st = ser_toks(ser)
        sy = set(re.findall(r"20\d\d", ser))
        nt = name_toks(nm)
        exp_ser = EXPLICIT_AV_SERIES_MAP.get(cid)

        best_rec = None
        best_sc = 0.0
        for rec in av_records:
            if is_robby != rec["is_robby"] or is_sec != rec["is_sec"]:
                continue
            if exp_ser:
                if rec["series"].lower() != exp_ser.lower():
                    continue
                ser_sc = 1.0
            else:
                if sy and rec["ser_years"] and not (sy & rec["ser_years"]):
                    continue
                if not st or not rec["ser_toks"]:
                    continue
                ser_sc = len(st & rec["ser_toks"]) / len(st | rec["ser_toks"])
                if ser_sc < 0.55:
                    continue
            if is_robby:
                n_sc = 1.0
            elif is_sec and ("secret" in nm.lower() and not (nt - st)):
                n_sc = 0.9
            else:
                if not nt or not rec["name_toks"]:
                    continue
                inter = len(nt & rec["name_toks"])
                if inter == 0:
                    continue
                n_sc = inter / max(len(nt), len(rec["name_toks"]))
                if n_sc < 0.5:
                    continue
            sc = ser_sc * 10.0 + n_sc * 5.0
            if sc > best_sc:
                best_sc = sc
                best_rec = rec

        if best_rec:
            try:
                out_p = PUBLIC_IMG_DIR / f"{it['id']}.webp"
                if save_webp_from_url(best_rec["url"], out_p, dry_run=args.dry_run):
                    it["image"] = f"/images/{it['id']}.webp"
                    it["imageSourceUrl"] = best_rec["url"]
                    switched_nonofficial += 1
            except Exception:
                pass

    if not args.dry_run:
        SONNY_DATA_FILE.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    tot_cols = len(data["collections"])
    tot_items = len(data["items"])
    print(
        f"\nSummary: {tot_cols} Sonny Angel series, {tot_items} figures "
        f"(backfilled={backfilled}, added_curated={added_cols}/{added_items}, "
        f"added_archive={extra_cols}/{extra_items}, toysez_new={toysez_added}, upgraded_overrides={upgraded_overrides}, "
        f"switched_nonofficial={switched_nonofficial}, removed={removed_cnt}, repaired={repaired_imgs})"
    )

    if not args.skip_prices:
        pool = (
            fetch_store_prices("https://toysez.com/collections/sonny-angel/products.json?limit=250&page={}", 5)
            + fetch_store_prices("https://ri-son.com/collections/sonny-angel/products.json?limit=250&page={}", 3)
            + fetch_store_prices("https://arttoyfamilia.com/collections/sonny-angel/products.json?limit=250&page={}", 3)
            + fetch_store_prices("https://gurashies.com/collections/sonny-angel/products.json?limit=250&page={}", 3)
        )
        refresh_shelf_prices("sonny-angel.json", pool, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
