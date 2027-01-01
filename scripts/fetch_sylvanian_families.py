#!/usr/bin/env python3
"""Unified, reproducible Sylvanian Families catalog & image sync for TrinketShelf.

Maintains the authoritative 50-set Sylvanian Families catalog
(`public/data/sylvanian-families.json`, 50 series / 339 figures):
  - Main Series (sf-01 .. sf-16 + sf-16a Baby Adventure + sf-16b Baby Magical Wizard Friends)
  - Kuji Lottery Japan Only (sf-17 .. sf-21 + sf-21b Kuji 2026 Starry Sky Pajama Party)
  - JP Store Lotteries (sf-22 .. sf-25)
  - Official Store 6-Figure Bags / Doki Doki Collection (sf-26 .. sf-31 + sf-31b Baby Space Costume)
  - Boxes (sf-32 .. sf-35 + sf-34b Hamburger Shop Children + sf-34c Space Costume Children)
  - Calico Critters (sf-36 .. sf-39)
  - Others / Newborns (sf-40 .. sf-44)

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
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path
from PIL import Image, ImageDraw

from common import (
    HEADERS,
    IMAGES_DIR,
    PROJECT_ROOT,
    download_and_normalize_image,
    fetch_json,
    fetch_store_prices,
    is_existing_series,
    refresh_shelf_prices,
    series_tokens,
    slugify,
)

SF_JSON = PROJECT_ROOT / "public" / "data" / "sylvanian-families.json"
KOBEE_BASE = "https://store.kobeejapan.net/collections/blind-bag/products.json?limit=250&page={}"

FETCH_HEADERS = {
    **HEADERS,
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
}

# Verified individual photo sources for sets not covered by Kobee's automated blind-bag matcher:
# id -> (image_url, source_url, optional_updated_name)
CURATED_PHOTO_SOURCES: dict[str, tuple[str, str, str | None]] = {
    # sf-03-baby-outdoor (9 figures from Sylvanian Resources set #694)
    "sf-03-baby-outdoor-justin-caramel-with-fishing-rod": (
        "https://sylvanianresources.com/pieces/BabyOutdoorSeriesCaramelDog.jpg",
        "https://sylvanianresources.com/set.php?id=694",
        None,
    ),
    "sf-03-baby-outdoor-albert-marshmallow-with-campfire-toasting-stick": (
        "https://sylvanianresources.com/pieces/BabyOutdoorSeriesMouse.jpg",
        "https://sylvanianresources.com/set.php?id=694",
        None,
    ),
    "sf-03-baby-outdoor-adelaide-outback-with-backpack": (
        "https://sylvanianresources.com/pieces/BabyOutdoorSeriesKoala.jpg",
        "https://sylvanianresources.com/set.php?id=694",
        None,
    ),
    "sf-03-baby-outdoor-joelynda-lopez-with-water-flask": (
        "https://sylvanianresources.com/pieces/BabyOutdoorSeriesChihuahua.jpg",
        "https://sylvanianresources.com/set.php?id=694",
        None,
    ),
    "sf-03-baby-outdoor-breeze-chocolate-with-treasure-chest": (
        "https://sylvanianresources.com/pieces/BabyOutdoorSeriesChocolateRabbit.jpg",
        "https://sylvanianresources.com/set.php?id=694",
        None,
    ),
    "sf-03-baby-outdoor-henry-periwinkle-with-flag": (
        "https://sylvanianresources.com/pieces/BabyOutdoorSeriesMilkRabbit.jpg",
        "https://sylvanianresources.com/set.php?id=694",
        None,
    ),
    "sf-03-baby-outdoor-gilly-golightly-with-scooter-safari-hat": (
        "https://sylvanianresources.com/pieces/BabyOutdoorSeriesSilkCat.jpg",
        "https://sylvanianresources.com/set.php?id=694",
        None,
    ),
    "sf-03-baby-outdoor-alfie-walnut-with-map-safari-hat": (
        "https://sylvanianresources.com/pieces/BabyOutdoorSeriesWalnutSquirrel.jpg",
        "https://sylvanianresources.com/set.php?id=694",
        None,
    ),
    "sf-03-baby-outdoor-mystery-ninth-figure-to-collect-apricot-sandy-with-fishing-boot": (
        "https://sylvanianresources.com/pieces/BabyOutdoorSeriesSecret2.jpg",
        "https://sylvanianresources.com/set.php?id=694",
        None,
    ),
    # sf-17-kuji-2021-shopping (8 figures from FamilyMart 2021 Fluffy Dream Collection Baby Shopping Kuji via Kobee Japan)
    "sf-17-kuji-2021-shopping-chocolate-rabbit-baby-shopping-kuji": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/DSC_6156.jpg?v=1795763975",
        "https://store.kobeejapan.net/collections/blind-bag",
        "Chocolate Rabbit Baby (Shopping Kuji)",
    ),
    "sf-17-kuji-2021-shopping-walnut-squirrel-baby-shopping-kuji": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/DSC_8071-1024x1024.jpg?v=1795763978",
        "https://store.kobeejapan.net/collections/blind-bag",
        "Deer Baby (Shopping Kuji)",
    ),
    "sf-17-kuji-2021-shopping-persian-cat-baby-shopping-kuji": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/DSC_7893-1024x1024.jpg?v=1795763976",
        "https://store.kobeejapan.net/collections/blind-bag",
        "Silk Cat Baby (Shopping Kuji)",
    ),
    "sf-17-kuji-2021-shopping-toy-poodle-baby-shopping-kuji": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/DSC_9392.jpg?v=1795763982",
        "https://store.kobeejapan.net/collections/blind-bag",
        "Koala Baby (Shopping Kuji)",
    ),
    "sf-17-kuji-2021-shopping-maple-cat-baby-shopping-kuji": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/DSC_9364.jpg?v=1795763983",
        "https://store.kobeejapan.net/collections/blind-bag",
        "Sheep Baby (Shopping Kuji)",
    ),
    "sf-17-kuji-2021-shopping-milk-rabbit-baby-shopping-kuji": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/DSC_9372.jpg?v=1795763978",
        "https://store.kobeejapan.net/collections/blind-bag",
        "Milk Rabbit Baby (Shopping Kuji)",
    ),
    "sf-17-kuji-2021-shopping-bear-baby-shopping-kuji": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/DSC_9395.jpg?v=1795763981",
        "https://store.kobeejapan.net/collections/blind-bag",
        "White Bear Baby (Shopping Kuji)",
    ),
    "sf-17-kuji-2021-shopping-marshmallow-mouse-baby-shopping-kuji": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/DSC_9388.jpg?v=1795763985",
        "https://store.kobeejapan.net/collections/blind-bag",
        "Marshmallow Mouse Baby (Shopping Kuji)",
    ),
    # sf-25-flower-sofas (6 figures from Kobee Japan 2025 Baby & Sofa Set)
    "sf-25-flower-sofas-chocolate-rabbit-baby-with-flower-sofa": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/IMG_1592-1024x1024.jpg?v=1796110935",
        "https://store.kobeejapan.net/products/1015371",
        "Chocolate Rabbit Baby with Flower Sofa",
    ),
    "sf-25-flower-sofas-persian-cat-baby-with-flower-sofa": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/IMG_1595-1024x1024.jpg?v=1796110937",
        "https://store.kobeejapan.net/products/1015374",
        "Persian Cat Baby with Flower Sofa",
    ),
    "sf-25-flower-sofas-fennec-fox-baby-with-flower-sofa": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/IMG_1596-1024x1024.jpg?v=1796110936",
        "https://store.kobeejapan.net/products/1015372",
        "Flora Rabbit Baby with Flower Sofa",
    ),
    "sf-25-flower-sofas-latte-cat-baby-with-flower-sofa": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/IMG_1593-1024x1024.jpg?v=1796110935",
        "https://store.kobeejapan.net/products/1015370",
        "Maple Cat Baby with Flower Sofa",
    ),
    "sf-25-flower-sofas-husky-baby-with-flower-sofa": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/IMG_1598-1024x1024.jpg?v=1796110938",
        "https://store.kobeejapan.net/products/1015375",
        "Husky Baby with Flower Sofa",
    ),
    "sf-25-flower-sofas-deer-baby-with-flower-sofa": (
        "https://cdn.shopify.com/s/files/1/0246/4386/2602/files/IMG_1597-1024x1024.jpg?v=1796110937",
        "https://store.kobeejapan.net/products/1015373",
        "Toy Poodle Baby with Flower Sofa",
    ),
    # sf-36-fruits-3 (6 figures from Cutie Collectibles Fruity Babies Series 3 CC2308 via Sylvanian Resources #787)
    "sf-36-fruits-3-sheep-baby-sean-fruits-3": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-sheep.jpg",
        "https://sylvanianresources.com/set.php?id=787",
        "Sheep Baby · Sean in Melon Costume (Fruits 3)",
    ),
    "sf-36-fruits-3-koala-baby-adelaide-fruits-3": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-koala.jpg",
        "https://sylvanianresources.com/set.php?id=787",
        "Koala Baby · Adelaide in Pear Costume (Fruits 3)",
    ),
    "sf-36-fruits-3-chocolate-rabbit-baby-fruits-3": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-giraffe.jpg",
        "https://sylvanianresources.com/set.php?id=787",
        "Giraffe Baby in Apple Costume (Fruits 3)",
    ),
    "sf-36-fruits-3-persian-cat-baby-fruits-3": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-elephant.jpg",
        "https://sylvanianresources.com/set.php?id=787",
        "Elephant Baby in Lemon Slice Costume (Fruits 3)",
    ),
    "sf-36-fruits-3-husky-baby-fruits-3": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-deer.jpg",
        "https://sylvanianresources.com/set.php?id=787",
        "Willow Deer Baby in Banana Costume (Fruits 3)",
    ),
    "sf-36-fruits-3-latte-cat-baby-fruits-3": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-fennec.jpg",
        "https://sylvanianresources.com/set.php?id=787",
        "Fennec Fox Baby in Pink Cherry Costume (Fruits 3)",
    ),
    # sf-37-fruits-4 (6 figures from Cutie Collectibles Fruity Babies Series 4 CC2309 via Sylvanian Resources #788)
    "sf-37-fruits-4-fennec-fox-baby-yulie-fruits-4": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-fennec3.jpg",
        "https://sylvanianresources.com/set.php?id=788",
        "Fennec Fox Baby · Yulie in Orange Slice Costume (Fruits 4)",
    ),
    "sf-37-fruits-4-deer-baby-fruits-4": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-deer2.jpg",
        "https://sylvanianresources.com/set.php?id=788",
        "Willow Deer Baby · Aster in Yellow Cherry Costume (Fruits 4)",
    ),
    "sf-37-fruits-4-walnut-squirrel-baby-fruits-4": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-giraffe2.jpg",
        "https://sylvanianresources.com/set.php?id=788",
        "Giraffe Baby · Brie in Lime Slice Costume (Fruits 4)",
    ),
    "sf-37-fruits-4-bear-baby-fruits-4": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-fennec-caleb.jpg",
        "https://sylvanianresources.com/set.php?id=788",
        "Fennec Fox Baby · Caleb in Peach Costume (Fruits 4)",
    ),
    "sf-37-fruits-4-striped-cat-baby-fruits-4": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-koala2.jpg",
        "https://sylvanianresources.com/set.php?id=788",
        "Koala Baby · Julie in Watermelon Costume (Fruits 4)",
    ),
    "sf-37-fruits-4-marshmallow-mouse-baby-fruits-4": (
        "https://sylvanianresources.com/pieces/cutie-collectibles-fruity-babies-series-4-piece-fennec2.jpg",
        "https://sylvanianresources.com/set.php?id=788",
        "Fennec Fox Baby · Rocco in Banana Costume (Fruits 4)",
    ),
}

# Verified white-background official group sheets cropped cleanly into individual portraits:
# id -> (sheet_url, source_url, crop_box, corner_masks, optional_updated_name)
_SHEET_VERY_BERRY = "https://static.wikia.nocookie.net/sylvanian/images/b/be/Very_Berry_Babies.jpg/revision/latest?cb=20240417064059"
_SHEET_MINI_PARTY = "https://static.wikia.nocookie.net/sylvanian/images/4/40/Mini_Party_Babies_Series.jpg/revision/latest?cb=20260309070907"
_SHEET_MINI_FAIRY = "https://static.wikia.nocookie.net/sylvanian/images/6/6f/Mini_Fairytale_Babies_Series.jpg/revision/latest?cb=20260413061809"
_SHEET_MINI_BLOOMING = "https://www.toys-shop.gr/400740-thickbox_default/the-sylvanian-families-mini-blooming-baby-series.jpg"
_SHEET_MINI_FOREST = "https://www.toys-shop.gr/380051-thickbox_default/sylvanian-families-mini-forest-costume-babies-series.jpg"
_SHEET_AQUA_BEAR_CRAB = "https://teenyweenyclub.com/wp-content/uploads/2022/08/aqua15.jpg"
_SHEET_SHOPPING_6 = "https://static.wikia.nocookie.net/sylvanian/images/6/6b/Baby_Shopping_Series_5794.jpg/revision/latest?cb=20260415061303"

CURATED_GROUP_CROPS: dict[
    str,
    tuple[str, str, tuple[float, float, float, float], list[tuple[float, float, float, float]], str | None],
] = {
    # sf-38-very-berry-babies (missing Bear Baby · Jason Osborne)
    "sf-38-very-berry-babies-bear-baby-jason-osborne": (
        _SHEET_VERY_BERRY,
        "https://sylvanianfamilies.fandom.com/wiki/Very_Berry_Babies",
        (0.05, 0.52, 0.50, 1.00),
        [],
        None,
    ),
    # sf-40-mini-party-babies (6 figures)
    "sf-40-mini-party-babies-owen-periwinkle-with-jack-in-a-box": (
        _SHEET_MINI_PARTY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.00, 0.00, 0.38, 0.56),
        [],
        None,
    ),
    "sf-40-mini-party-babies-chocolate-rabbit-baby-flora-philip-or-fauna-chocolate-with-party-hat": (
        _SHEET_MINI_PARTY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.38, 0.00, 0.62, 0.54),
        [(0.80, 0.70, 1.00, 1.00)],
        None,
    ),
    "sf-40-mini-party-babies-mary-marshmallow-with-hoopla-game": (
        _SHEET_MINI_PARTY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.59, 0.00, 1.00, 0.53),
        [(0.00, 0.00, 0.12, 0.35)],
        None,
    ),
    "sf-40-mini-party-babies-rae-husky-with-piano": (
        _SHEET_MINI_PARTY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.00, 0.578, 0.36, 1.00),
        [],
        None,
    ),
    "sf-40-mini-party-babies-blake-persian-with-bowling-game": (
        _SHEET_MINI_PARTY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.36, 0.53, 0.72, 1.00),
        [],
        None,
    ),
    "sf-40-mini-party-babies-john-splashy-in-gift-box": (
        _SHEET_MINI_PARTY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.72, 0.52, 1.00, 1.00),
        [],
        None,
    ),
    # sf-41-mini-fairytale-babies (6 figures)
    "sf-41-mini-fairytale-babies-splashy-otter-baby-nicola-or-john-as-the-genie": (
        _SHEET_MINI_FAIRY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.00, 0.00, 0.39, 0.50),
        [(0.88, 0.00, 1.00, 0.35)],
        None,
    ),
    "sf-41-mini-fairytale-babies-rae-husky-as-bashful": (
        _SHEET_MINI_FAIRY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.35, 0.00, 0.60, 0.50),
        [(0.00, 0.65, 0.18, 1.00)],
        None,
    ),
    "sf-41-mini-fairytale-babies-mary-marshmallow-or-elizabeth-marshmallow-as-tinkerbell": (
        _SHEET_MINI_FAIRY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.59, 0.00, 1.00, 0.50),
        [],
        None,
    ),
    "sf-41-mini-fairytale-babies-nicolo-fontana-as-peter-pan": (
        _SHEET_MINI_FAIRY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.05, 0.52, 0.35, 1.00),
        [],
        None,
    ),
    "sf-41-mini-fairytale-babies-kaya-fennec-as-snow-white": (
        _SHEET_MINI_FAIRY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.35, 0.52, 0.64, 1.00),
        [],
        None,
    ),
    "sf-41-mini-fairytale-babies-chocolate-rabbit-baby-philip-flora-or-fauna-as-thumbelina": (
        _SHEET_MINI_FAIRY,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.63, 0.50, 1.00, 1.00),
        [],
        None,
    ),
    # sf-43-mini-blooming-babies (Epoch 5882, 6 figures)
    "sf-43-mini-blooming-babies-husky-baby-with-mushroom-hat": (
        _SHEET_MINI_BLOOMING,
        "https://www.toys-shop.gr/en/p/toys/dolls/miniatures/1077071-epoch-sylvanian-families-the-sylvanian-families-mini-blooming-baby-series-5882.html",
        (0.195, 0.240, 0.365, 0.456),
        [],
        None,
    ),
    "sf-43-mini-blooming-babies-splashy-otter-baby-in-tree-costume": (
        _SHEET_MINI_BLOOMING,
        "https://www.toys-shop.gr/en/p/toys/dolls/miniatures/1077071-epoch-sylvanian-families-the-sylvanian-families-mini-blooming-baby-series-5882.html",
        (0.390, 0.220, 0.602, 0.476),
        [(0.86, 0.985, 1.00, 1.00)],
        None,
    ),
    "sf-43-mini-blooming-babies-sleeping-chocolate-rabbit-baby-in-tulip": (
        _SHEET_MINI_BLOOMING,
        "https://www.toys-shop.gr/en/p/toys/dolls/miniatures/1077071-epoch-sylvanian-families-the-sylvanian-families-mini-blooming-baby-series-5882.html",
        (0.648, 0.235, 0.785, 0.505),
        [],
        None,
    ),
    "sf-43-mini-blooming-babies-persian-cat-baby-with-wings-on-cloud": (
        _SHEET_MINI_BLOOMING,
        "https://www.toys-shop.gr/en/p/toys/dolls/miniatures/1077071-epoch-sylvanian-families-the-sylvanian-families-mini-blooming-baby-series-5882.html",
        (0.172, 0.456, 0.390, 0.770),
        [],
        None,
    ),
    "sf-43-mini-blooming-babies-fennec-fox-baby-on-cloud-with-flower": (
        _SHEET_MINI_BLOOMING,
        "https://www.toys-shop.gr/en/p/toys/dolls/miniatures/1077071-epoch-sylvanian-families-the-sylvanian-families-mini-blooming-baby-series-5882.html",
        (0.400, 0.476, 0.646, 0.765),
        [(0.71, 0.60, 1.00, 0.745), (0.80, 0.745, 1.00, 1.00)],
        None,
    ),
    "sf-43-mini-blooming-babies-latte-cat-baby-with-watering-can": (
        _SHEET_MINI_BLOOMING,
        "https://www.toys-shop.gr/en/p/toys/dolls/miniatures/1077071-epoch-sylvanian-families-the-sylvanian-families-mini-blooming-baby-series-5882.html",
        (0.575, 0.545, 0.815, 0.755),
        [(0.00, 0.00, 0.30, 0.32), (0.00, 0.65, 0.10, 1.00)],
        None,
    ),
    # sf-44-mini-forest-costume-babies (Epoch 5881, 6 figures)
    "sf-44-mini-forest-costume-babies-drake-husky-with-acorn-hat": (
        _SHEET_MINI_FOREST,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.200, 0.228, 0.340, 0.486),
        [],
        None,
    ),
    "sf-44-mini-forest-costume-babies-flora-chocolate-with-lily-of-the-valley": (
        _SHEET_MINI_FOREST,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.415, 0.228, 0.627, 0.486),
        [],
        None,
    ),
    "sf-44-mini-forest-costume-babies-baby-in-mushroom-costume": (
        _SHEET_MINI_FOREST,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.627, 0.228, 0.830, 0.486),
        [],
        None,
    ),
    "sf-44-mini-forest-costume-babies-owen-periwinkle-with-leaf-raft": (
        _SHEET_MINI_FOREST,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.155, 0.486, 0.415, 0.770),
        [],
        None,
    ),
    "sf-44-mini-forest-costume-babies-kangaroo-baby-in-apple-costume": (
        _SHEET_MINI_FOREST,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.435, 0.486, 0.585, 0.770),
        [],
        None,
    ),
    "sf-44-mini-forest-costume-babies-brianna-persian-with-green-leaf": (
        _SHEET_MINI_FOREST,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags/Mini_Babies",
        (0.625, 0.486, 0.845, 0.770),
        [],
        None,
    ),
    # sf-26-aqua-parade (6th figure: Baby Bear With Light Blue Crab Hat, cropped to exclude watermark)
    "sf-26-aqua-parade-baby-bear-with-light-blue-crab-hat": (
        _SHEET_AQUA_BEAR_CRAB,
        "https://teenyweenyclub.com/dokidoki_aquaparade/",
        (0.20, 0.06, 0.82, 0.82),
        [],
        None,
    ),
    # sf-42-6-figure-baby-shopping (Epoch 5794, 6 figures)
    "sf-42-6-figure-baby-shopping-walnut-squirrel-baby-with-shopping-cart": (
        _SHEET_SHOPPING_6,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags",
        (0.00, 0.00, 0.42, 0.56),
        [],
        "Midnight Cat Baby with Shopping Cart",
    ),
    "sf-42-6-figure-baby-shopping-chocolate-rabbit-baby-with-bread": (
        _SHEET_SHOPPING_6,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags",
        (0.41, 0.00, 0.66, 0.52),
        [],
        "Chocolate Rabbit Baby with Bread",
    ),
    "sf-42-6-figure-baby-shopping-silk-cat-baby-with-cash-register": (
        _SHEET_SHOPPING_6,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags",
        (0.65, 0.00, 1.00, 0.52),
        [(0.00, 0.00, 0.08, 0.25)],
        "Striped Cat Baby with Cash Register",
    ),
    "sf-42-6-figure-baby-shopping-toy-poodle-baby-with-popcorn-cart": (
        _SHEET_SHOPPING_6,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags",
        (0.00, 0.552, 0.415, 1.00),
        [(0.93, 0.30, 1.00, 0.70)],
        "Milk Rabbit Baby with Milk & Eggs",
    ),
    "sf-42-6-figure-baby-shopping-bear-baby-with-toast": (
        _SHEET_SHOPPING_6,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags",
        (0.39, 0.52, 0.64, 1.00),
        [(0.00, 0.75, 0.16, 1.00)],
        "Polar Bear Baby with Ice Cream",
    ),
    "sf-42-6-figure-baby-shopping-marshmallow-mouse-baby-with-grocery-basket": (
        _SHEET_SHOPPING_6,
        "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags",
        (0.63, 0.52, 1.00, 1.00),
        [],
        "Koala Baby with Grocery Basket",
    ),
}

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
    "sf-16a-baby-adventure": "2026",
    "sf-16b-baby-magical-wizard-friends": "2026",
    "sf-17-kuji-2021-shopping": "2021",
    "sf-18-kuji-2022-undersea": "2022",
    "sf-19-kuji-2023-forest": "2023",
    "sf-20-kuji-2024-delicious-parade": "2024",
    "sf-21-kuji-2025-happy-sweets": "2025",
    "sf-21b-kuji-2026-starry-sky-pajama-party": "2026",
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
    "sf-31b-space-costume": "2026",
    "sf-32-seaside-friends-children": "2024",
    "sf-33-milky-way-children": "2025",
    "sf-34-tea-party-children": "2025",
    "sf-34b-hamburger-shop-children": "2026",
    "sf-34c-space-costume-children": "2026",
    "sf-35-mermaid-baby-furniture": "2023",
    "sf-36-fruits-3": "2025",
    "sf-37-fruits-4": "2025",
    "sf-38-very-berry-babies": "2023",
    "sf-39-bistro-babies": "2025",
    "sf-40-mini-party-babies": "2025",
    "sf-41-mini-fairytale-babies": "2025",
    "sf-43-mini-blooming-babies": "2025",
    "sf-44-mini-forest-costume-babies": "2025",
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


def fetch_image_bytes(url: str, timeout: int = 25) -> bytes:
    headers = {"User-Agent": "Mozilla/5.0"} if "wikia.nocookie.net" in url else FETCH_HEADERS
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def save_normalized_webp(
    src_img: Image.Image,
    dest_path: Path,
    size: int = 512,
    inner_size: int = 480,
    quality: int = 88,
) -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    rgba = src_img.convert("RGBA")
    bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    comp = Image.alpha_composite(bg, rgba).convert("RGB")
    canvas = Image.new("RGB", (size, size), (255, 255, 255))
    scale = min(inner_size / comp.width, inner_size / comp.height)
    nw, nh = max(1, int(comp.width * scale)), max(1, int(comp.height * scale))
    resized = comp.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas.paste(resized, ((size - nw) // 2, (size - nh) // 2))
    canvas.save(dest_path, "WEBP", quality=quality)
    return dest_path


def download_and_normalize_sf_image(url: str, dest_path: Path) -> Path:
    raw = fetch_image_bytes(url)
    return save_normalized_webp(Image.open(BytesIO(raw)), dest_path)


def save_cropped_webp(
    sheet_img: Image.Image,
    box: tuple[float, float, float, float],
    masks: list[tuple[float, float, float, float]],
    dest_path: Path,
) -> Path:
    w, h = sheet_img.size
    x0, y0, x1, y1 = int(w * box[0]), int(h * box[1]), int(w * box[2]), int(h * box[3])
    sub = sheet_img.crop((x0, y0, x1, y1)).convert("RGB")
    if masks:
        draw = ImageDraw.Draw(sub)
        sw, sh = sub.size
        for mx0, my0, mx1, my1 in masks:
            draw.rectangle(
                [int(sw * mx0), int(sh * my0), int(sw * mx1), int(sh * my1)],
                fill=(255, 255, 255),
            )
    gray = sub.convert("L")
    mask = gray.point(lambda p: 255 if p < 245 else 0)
    bbox = mask.getbbox()
    if bbox:
        l, t, r, b = bbox
        sub = sub.crop((max(0, l - 6), max(0, t - 6), min(sub.width, r + 6), min(sub.height, b + 6)))
    return save_normalized_webp(sub, dest_path)


# Known Kobee Japan JP-translated series names already covered under EN titles in the catalog
SKIP_KOBEE_COVERED_SERIES = {
    "baby collection secret forest series",
    "baby craft lovers series",
    "baby dreamy marine series",
    "baby mysterious wizard series",
    "baby sea friends series",
    "baby stylish hair series",
    "baby sweets series",
    "dreamy parade series",
    "fairy forest friends series",
    "flower garden friends series",
    "lets play in the forest series",
}


def discover_kobee_new_sets(
    data: dict,
    prods: list[dict],
    download_tasks: list[tuple[str, str, Path]],
) -> tuple[int, int]:
    """Discover newly released Sylvanian Families blind-bag series from Kobee Japan."""
    existing_token_sets = [series_tokens(c.get("shortName") or c["name"]) for c in data["collections"]]
    existing_col_ids = {c["id"] for c in data["collections"]}
    used_ids = {it["id"] for it in data["items"]}
    existing_urls = {
        u
        for it in data["items"]
        for u in (it.get("sourceUrl"), it.get("imageSourceUrl"))
        if u
    }

    groups: dict[tuple[str, str], list[dict]] = {}
    for p in prods:
        t = (p.get("title") or "").strip()
        tl = t.lower()
        if "[used]" in tl or any(pat in tl for pat in SKIP_PACK_PATTERNS):
            continue
        m = re.match(
            r"^(.+?Series(?:\s+\d+)?)\s+(.+?)\s+(20\d\d)\s+Sylvanian\s+Families",
            t,
            flags=re.I,
        )
        if not m:
            continue
        ser = re.sub(r"\s+", " ", m.group(1)).strip()
        fig = re.sub(r"\s+", " ", m.group(2)).strip()
        yr = m.group(3)
        if "blind bag" in fig.lower():
            continue
        imgs = p.get("images") or []
        if not imgs or not imgs[0].get("src"):
            continue
        handle = p.get("handle", "")
        prod_url = f"https://store.kobeejapan.net/products/{handle}" if handle else "https://store.kobeejapan.net/collections/blind-bag"
        groups.setdefault((ser, yr), []).append({
            "name": fig,
            "img": imgs[0]["src"],
            "url": prod_url,
            "secret": "secret" in fig.lower() or "mystery" in fig.lower(),
        })

    added_cols = 0
    added_items = 0
    for (ser, yr), figs in sorted(groups.items(), key=lambda kv: kv[0][1], reverse=True):
        if len(figs) < 4:
            continue
        if ser.lower() in SKIP_KOBEE_COVERED_SERIES or is_existing_series(ser, existing_token_sets):
            continue
        overlap_urls = sum(1 for f in figs if f["url"] in existing_urls or f["img"] in existing_urls)
        if overlap_urls >= 2:
            continue

        cid = f"sf-{slugify(ser)}"
        if cid in existing_col_ids:
            continue
        existing_col_ids.add(cid)
        existing_token_sets.append(series_tokens(ser))

        data["collections"].insert(0, {
            "id": cid,
            "name": f"Sylvanian Families · {ser}",
            "shortName": ser,
            "subtitle": f"Blind Bag Series ({len(figs)} figures)",
            "releaseDate": yr,
            "maker": "Epoch",
            "accent": "#7A9E7E",
            "accentSoft": "#EEF6EF",
            "accentText": "#3E6342",
            "emoji": "🌼",
        })
        added_cols += 1
        print(f"  [KOBEE JAPAN] +{cid}: {ser} ({len(figs)} figs, {yr})")

        for f in figs:
            iid = f"{cid}-{slugify(f['name'])}"
            if iid in used_ids:
                n = 2
                while f"{iid}-{n}" in used_ids:
                    n += 1
                iid = f"{iid}-{n}"
            used_ids.add(iid)
            out_path = IMAGES_DIR / f"{iid}.webp"
            download_tasks.append((iid, f["img"], out_path))
            data["items"].append({
                "id": iid,
                "collectionId": cid,
                "name": f["name"],
                "series": ser,
                "rarity": "Secret" if f["secret"] else "Regular",
                "image": f"/images/{iid}.webp",
                "sourceUrl": f["url"],
                "imageSourceUrl": f["img"],
                "priceSourceUrl": f["url"],
            })
            added_items += 1

    return added_cols, added_items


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

    # Apply curated photo upgrades (individual URLs + official white-bg group sheet crops)
    upgraded_svgs = 0
    download_tasks: list[tuple[str, str, Path]] = []
    crop_tasks: list[tuple[str, str, tuple[float, float, float, float], list[tuple[float, float, float, float]], Path]] = []

    for it in data["items"]:
        iid = it["id"]
        if iid in CURATED_PHOTO_SOURCES:
            img_url, src_url, new_name = CURATED_PHOTO_SOURCES[iid]
            old_svg = IMAGES_DIR / f"{iid}.svg"
            new_webp = IMAGES_DIR / f"{iid}.webp"
            changed = False
            if it.get("image") != f"/images/{iid}.webp":
                it["image"] = f"/images/{iid}.webp"
                changed = True
                upgraded_svgs += 1
            if it.get("imageSourceUrl") != img_url:
                it["imageSourceUrl"] = img_url
                changed = True
            if it.get("sourceUrl") != src_url:
                it["sourceUrl"] = src_url
                changed = True
            if new_name and it.get("name") != new_name:
                it["name"] = new_name
                changed = True
            if changed:
                meta_updated += 1
            if not new_webp.is_file() or args.refresh_images or changed:
                download_tasks.append((iid, img_url, new_webp))
            if not args.dry_run and old_svg.exists():
                old_svg.unlink()
        elif iid in CURATED_GROUP_CROPS:
            sheet_url, src_url, box, masks, new_name = CURATED_GROUP_CROPS[iid]
            old_svg = IMAGES_DIR / f"{iid}.svg"
            new_webp = IMAGES_DIR / f"{iid}.webp"
            changed = False
            if it.get("image") != f"/images/{iid}.webp":
                it["image"] = f"/images/{iid}.webp"
                changed = True
                upgraded_svgs += 1
            if it.get("imageSourceUrl") != sheet_url:
                it["imageSourceUrl"] = sheet_url
                changed = True
            if it.get("sourceUrl") != src_url:
                it["sourceUrl"] = src_url
                changed = True
            if new_name and it.get("name") != new_name:
                it["name"] = new_name
                changed = True
            if changed:
                meta_updated += 1
            if not new_webp.is_file() or args.refresh_images or changed:
                crop_tasks.append((iid, sheet_url, box, masks, new_webp))
            if not args.dry_run and old_svg.exists():
                old_svg.unlink()

    # Discover newly released blind-bag series from Kobee Japan
    kobee_prods = fetch_kobee_products()
    discovered_cols, discovered_items = discover_kobee_new_sets(data, kobee_prods, download_tasks)

    # Optional: upgrade remaining .svg placeholders using live Kobee Japan individual listings
    if args.upgrade_svgs:
        prods = kobee_prods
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
    queued_ids = {iid for iid, _, _ in download_tasks} | {iid for iid, _, _, _, _ in crop_tasks}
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

        if img_rel.endswith(".webp") and it["id"] not in queued_ids:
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
                pool.submit(download_and_normalize_sf_image, url, out_path): iid
                for iid, url, out_path in download_tasks
            }
            for fut in as_completed(futs):
                try:
                    fut.result()
                except Exception as exc:
                    print(f"  WARN {futs[fut]}: {exc}")

    if crop_tasks and not args.dry_run:
        print(f"Cropping {len(crop_tasks)} Sylvanian Families WebP photos from official group sheets...")
        sheet_cache: dict[str, Image.Image] = {}
        for iid, sheet_url, box, masks, out_path in crop_tasks:
            try:
                if sheet_url not in sheet_cache:
                    sheet_cache[sheet_url] = Image.open(BytesIO(fetch_image_bytes(sheet_url))).convert("RGB")
                save_cropped_webp(sheet_cache[sheet_url], box, masks, out_path)
            except Exception as exc:
                print(f"  WARN crop {iid}: {exc}")

    if not args.dry_run and (meta_updated or upgraded_svgs or discovered_items):
        SF_JSON.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    webps = sum(1 for i in data["items"] if i["image"].endswith(".webp"))
    svgs = sum(1 for i in data["items"] if i["image"].endswith(".svg"))
    print(
        f"Summary: {len(data['collections'])} Sylvanian Families series, {len(data['items'])} figures "
        f"({webps} WebP, {svgs} SVG | discovered=+{discovered_cols}/{discovered_items}, "
        f"meta_updated={meta_updated}, upgraded_svgs={upgraded_svgs}, "
        f"repaired_webp={repaired_webp}, repaired_svg={repaired_svg})"
    )

    if not args.skip_prices:
        pool = fetch_store_prices("https://store.kobeejapan.net/collections/blind-bag/products.json?limit=250&page={}", 3)
        refresh_shelf_prices("sylvanian-families.json", pool, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
