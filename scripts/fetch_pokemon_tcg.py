#!/usr/bin/env python3
"""Unified Pokémon TCG catalog & market-price fetcher for TrinketShelf.

Generates and maintains the single `public/data/pokemon-tcg.json` catalog
(`{ "collections": PokemonSetMeta[], "items": CatalogItem[] }`) from three sources:

  1. English sets & Grand Master variants (`PokemonTCG/pokemon-tcg-data`):
     1st Edition (WotC), Reverse Holo, and Prismatic Evolutions Master Ball.
  2. Simplified Chinese 'Reward Round' (`CSV4C` / 嘉奖回合) Master Set:
     Checklist, Chinese-exclusive scans, Poké Ball & Master Ball variants, and
     market prices from PriceCharting (with Scarlet & Violet fallback artwork).
  3. Real TCGplayer Market Prices (`tcgcsv.com/tcgplayer/3/`):
     Exact per-card & per-variant market prices plus recalculated `estimatedTotal`
     on every set.

Usage:
  python3 scripts/fetch_pokemon_tcg.py                # Full rebuild + CSV4C + TCGplayer prices
  python3 scripts/fetch_pokemon_tcg.py --prices-only  # Refresh TCGplayer + CSV4C prices in-place
  python3 scripts/fetch_pokemon_tcg.py --skip-prices  # Rebuild sets without TCGplayer lookup
  python3 scripts/fetch_pokemon_tcg.py --skip-csv4c   # Skip Simplified Chinese CSV4C set
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from common import PROJECT_ROOT

POKEMON_JSON = PROJECT_ROOT / "public" / "data" / "pokemon-tcg.json"
TCGCSV_BASE_URL = "https://tcgcsv.com/tcgplayer/3"
TCGCSV_UA = "TrinketShelf/1.0 (https://github.com/howardc)"
PC_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"

ERA_COLORS = {
    "Mega Evolution": ("#D94862", "#FDECEF", "#8F2237", "⚡"),
    "Scarlet & Violet": ("#C84B5A", "#FDECEF", "#872633", "✨"),
    "Sword & Shield": ("#4A7EC7", "#EBF2FC", "#244B85", "⚔️"),
    "Sun & Moon": ("#E08A3C", "#FDF3E7", "#945214", "☀️"),
    "XY": ("#5B6BC0", "#ECEEFB", "#313E85", "💎"),
    "Black & White": ("#4D5566", "#EEF0F4", "#272C36", "☯️"),
    "HeartGold & SoulSilver": ("#C99A3B", "#FCF6E6", "#825E16", "💛"),
    "Platinum": ("#6D8399", "#EFF3F7", "#3A4E61", "🪙"),
    "Diamond & Pearl": ("#5A8FB8", "#ECF4F8", "#2B5B7D", "💠"),
    "EX": ("#B85C4A", "#FBF0ED", "#7A3224", "🔥"),
    "E-Card": ("#5C9E62", "#ECF6ED", "#2F6634", "🃏"),
    "Neo": ("#7C65B8", "#F1EEFA", "#4D3885", "🌙"),
    "Gym": ("#C97B63", "#FAF0EC", "#874532", "🏟️"),
    "Base": ("#D4A034", "#FDF7E6", "#876110", "👑"),
    "POP": ("#4F94A8", "#EAF5F8", "#2A6070", "🎁"),
    "NP": ("#6B8E78", "#EEF5F0", "#355440", "⭐"),
    "Other": ("#7A7485", "#F2F1F5", "#474252", "🎴"),
}

WOTC_FIRST_ED_SETS = {
    "base1", "base2", "base3", "base5", "gym1", "gym2", "neo1", "neo2", "neo3", "neo4"
}

REVERSE_HOLO_ERAS = {
    "Mega Evolution", "Scarlet & Violet", "Sword & Shield", "Sun & Moon",
    "XY", "Black & White", "HeartGold & SoulSilver", "Platinum",
    "Diamond & Pearl", "EX", "E-Card",
}

REVERSE_ELIGIBLE_RARITIES = {
    "Common", "Uncommon", "Rare", "Rare Holo",
}

EXACT_GROUP_OVERRIDES: dict[str, list[str]] = {
    "base1": ["Base Set"],
    "base2": ["Jungle"],
    "base3": ["Fossil"],
    "base4": ["Base Set 2"],
    "base5": ["Team Rocket"],
    "base6": ["Legendary Collection"],
    "basep": ["WoTC Promo"],
    "gym1": ["Gym Heroes"],
    "gym2": ["Gym Challenge"],
    "neo1": ["Neo Genesis"],
    "neo2": ["Neo Discovery"],
    "neo3": ["Neo Revelation"],
    "neo4": ["Neo Destiny"],
    "si1": ["Southern Islands"],
    "ecard1": ["Expedition"],
    "ecard2": ["Aquapolis"],
    "ecard3": ["Skyridge"],
    "ex1": ["Ruby and Sapphire", "EX Ruby & Sapphire"],
    "ex2": ["Sandstorm", "EX Sandstorm"],
    "ex3": ["EX Dragon", "Dragon"],
    "ex4": ["Team Magma vs Team Aqua", "EX Team Magma vs Team Aqua"],
    "ex5": ["Hidden Legends", "EX Hidden Legends"],
    "ex6": ["FireRed & LeafGreen", "EX FireRed & LeafGreen"],
    "ex7": ["Team Rocket Returns", "EX Team Rocket Returns"],
    "ex8": ["EX Deoxys", "Deoxys"],
    "ex9": ["EX Emerald", "Emerald"],
    "ex10": ["EX Unseen Forces", "Unseen Forces"],
    "ex11": ["EX Delta Species", "Delta Species"],
    "ex12": ["EX Legend Maker", "Legend Maker"],
    "ex13": ["EX Holon Phantoms", "Holon Phantoms"],
    "ex14": ["EX Crystal Guardians", "Crystal Guardians"],
    "ex15": ["EX Dragon Frontiers", "Dragon Frontiers"],
    "ex16": ["EX Power Keepers", "Power Keepers"],
    "tk1a": ["EX Trainer Kit 1: Latias & Latios"],
    "tk1b": ["EX Trainer Kit 1: Latias & Latios"],
    "tk2a": ["EX Trainer Kit 2: Plusle & Minun"],
    "tk2b": ["EX Trainer Kit 2: Plusle & Minun"],
    "ru1": ["Rumble"],
    "mcd21": ["McDonald's 25th Anniversary Promos"],
    "np": ["Nintendo Promos"],
    "dp1": ["Diamond and Pearl"],
    "dp2": ["Mysterious Treasures"],
    "dp3": ["Secret Wonders"],
    "dp4": ["Great Encounters"],
    "dp5": ["Majestic Dawn"],
    "dp6": ["Legends Awakened"],
    "dp7": ["Stormfront"],
    "dpp": ["Diamond and Pearl Promos"],
    "pl1": ["Platinum"],
    "pl2": ["Rising Rivals"],
    "pl3": ["Supreme Victors"],
    "pl4": ["Arceus"],
    "hgss1": ["HeartGold SoulSilver"],
    "hgss2": ["Unleashed"],
    "hgss3": ["Undaunted"],
    "hgss4": ["Triumphant"],
    "hsp": ["HGSS Promos"],
    "col1": ["Call of Legends"],
    "bw1": ["Black and White"],
    "bw2": ["Emerging Powers"],
    "bw3": ["Noble Victories"],
    "bw4": ["Next Destinies"],
    "bw5": ["Dark Explorers"],
    "bw6": ["Dragons Exalted"],
    "bw7": ["Boundaries Crossed"],
    "bw8": ["Plasma Storm"],
    "bw9": ["Plasma Freeze"],
    "bw10": ["Plasma Blast"],
    "bw11": ["Legendary Treasures"],
    "bwp": ["Black and White Promos"],
    "dv1": ["Dragon Vault"],
    "xy0": ["XY - Kalos Starter Set"],
    "xy1": ["XY Base Set"],
    "xy2": ["XY - Flashfire"],
    "xy3": ["XY - Furious Fists"],
    "xy4": ["XY - Phantom Forces"],
    "xy5": ["XY - Primal Clash"],
    "xy6": ["XY - Roaring Skies"],
    "xy7": ["XY - Ancient Origins"],
    "xy8": ["XY - BREAKthrough"],
    "xy9": ["XY - BREAKpoint"],
    "xy10": ["XY - Fates Collide"],
    "xy11": ["XY - Steam Siege"],
    "xy12": ["XY - Evolutions"],
    "xyp": ["XY Promos"],
    "dc1": ["Double Crisis"],
    "g1": ["Generations"],
    "sm1": ["SM Base Set"],
    "sm2": ["SM - Guardians Rising"],
    "sm3": ["SM - Burning Shadows"],
    "sm35": ["Shining Legends"],
    "sm4": ["SM - Crimson Invasion"],
    "sm5": ["SM - Ultra Prism"],
    "sm6": ["SM - Forbidden Light"],
    "sm7": ["SM - Celestial Storm"],
    "sm75": ["Dragon Majesty"],
    "sm8": ["SM - Lost Thunder"],
    "sm9": ["SM - Team Up"],
    "sm10": ["SM - Unbroken Bonds"],
    "sm11": ["SM - Unified Minds"],
    "sm115": ["Hidden Fates"],
    "sm12": ["SM - Cosmic Eclipse"],
    "smp": ["SM Promos"],
    "det1": ["Detective Pikachu"],
    "sma": ["Hidden Fates: Shiny Vault"],
    "swsh1": ["SWSH01: Sword & Shield Base Set"],
    "swsh2": ["SWSH02: Rebel Clash"],
    "swsh3": ["SWSH03: Darkness Ablaze"],
    "swsh35": ["Champion's Path"],
    "swsh4": ["SWSH04: Vivid Voltage"],
    "swsh45": ["Shining Fates"],
    "swsh45sv": ["Shining Fates: Shiny Vault"],
    "swsh5": ["SWSH05: Battle Styles"],
    "swsh6": ["SWSH06: Chilling Reign"],
    "swsh7": ["SWSH07: Evolving Skies"],
    "swsh8": ["SWSH08: Fusion Strike"],
    "swsh9": ["SWSH09: Brilliant Stars"],
    "swsh9tg": ["SWSH09: Brilliant Stars Trainer Gallery"],
    "swsh10": ["SWSH10: Astral Radiance"],
    "swsh10tg": ["SWSH10: Astral Radiance Trainer Gallery"],
    "swsh11": ["SWSH11: Lost Origin"],
    "swsh11tg": ["SWSH11: Lost Origin Trainer Gallery"],
    "swsh12": ["SWSH12: Silver Tempest"],
    "swsh12tg": ["SWSH12: Silver Tempest Trainer Gallery"],
    "swsh12pt5": ["Crown Zenith"],
    "swsh12pt5gg": ["Crown Zenith: Galarian Gallery"],
    "swshp": ["SWSH: Sword & Shield Promo Cards"],
    "cel25": ["Celebrations"],
    "cel25c": ["Celebrations: Classic Collection"],
    "pgo": ["Pokemon GO"],
    "sv1": ["SV01: Scarlet & Violet Base Set"],
    "sv2": ["SV02: Paldea Evolved"],
    "sv3": ["SV03: Obsidian Flames"],
    "sv3pt5": ["SV: Scarlet & Violet 151"],
    "sv4": ["SV04: Paradox Rift"],
    "sv4pt5": ["SV: Paldean Fates"],
    "sv5": ["SV05: Temporal Forces"],
    "sv6": ["SV06: Twilight Masquerade"],
    "sv6pt5": ["SV: Shrouded Fable"],
    "sv7": ["SV07: Stellar Crown"],
    "sv8": ["SV08: Surging Sparks"],
    "sv8pt5": ["SV: Prismatic Evolutions"],
    "sv9": ["SV09: Journey Together"],
    "sv10": ["SV10: Destined Rivals"],
    "svp": ["SV: Scarlet & Violet Promo Cards"],
    "zsv10pt5": ["SV: Black Bolt"],
    "rsv10pt5": ["SV: White Flare"],
    "me1": ["ME01: Mega Evolution"],
    "me2": ["ME02: Phantasmal Flames"],
    "me2pt5": ["ME: Ascended Heroes"],
    "me3": ["ME03: Perfect Order"],
    "me4": ["ME04: Chaos Rising"],
    "me5": ["ME05: Emerald Storm"],
    "me6": ["ME06: Delta Reign"],
    "mep": ["ME: Mega Evolution Promo"],
    "fut20": ["Pokemon Futsal Promos"],
}


# ---------------------------------------------------------------------------
# Stage 1: English sets & Grand Master variants (PokemonTCG/pokemon-tcg-data)
# ---------------------------------------------------------------------------

def map_app_rarity(tcg_rarity: str, card_num: str, printed_total: int) -> str:
    r = (tcg_rarity or "").lower()
    if any(
        k in r
        for k in (
            "secret", "special illustration", "hyper rare", "rainbow",
            "gold", "shiny rare", "amazing rare", "mega hyper",
        )
    ):
        return "Secret"
    if card_num.isdigit() and printed_total > 0 and int(card_num) > printed_total:
        return "Secret"
    if any(
        k in r
        for k in (
            "illustration", "ultra rare", "double rare", "ace spec", "holo",
            "vmax", "vstar", "gx", "ex", "v", "radiant", "promo",
            "trainer gallery", "shining", "prism", "break", "legend", "prime",
        )
    ):
        return "Special"
    return "Regular"


def estimate_card_price(tcg_rarity: str, era: str, variant_kind: str, card_num: str, printed_total: int) -> float:
    r = (tcg_rarity or "").lower()
    is_vintage = era in ("Base", "Gym", "Neo", "E-Card")
    is_mid = era in ("EX", "Diamond & Pearl", "Platinum", "HeartGold & SoulSilver", "Black & White")

    if "special illustration" in r or "mega hyper" in r:
        base = 55.0
    elif "hyper rare" in r or "rainbow" in r or "secret" in r:
        base = 28.0
    elif "illustration rare" in r:
        base = 12.0
    elif "ultra rare" in r or "ace spec" in r or "vmax" in r or "vstar" in r or "gx" in r:
        base = 7.5
    elif "double rare" in r or r.endswith(" ex") or r == "rare holo v":
        base = 2.5
    elif "holo" in r or "shining" in r or "prime" in r or "legend" in r:
        base = 18.0 if is_vintage else (8.0 if is_mid else 0.75)
    elif "promo" in r:
        base = 4.0
    elif "rare" in r:
        base = 3.5 if is_vintage else (1.5 if is_mid else 0.45)
    elif "uncommon" in r:
        base = 1.0 if is_vintage else 0.2
    else:
        base = 0.5 if is_vintage else 0.12

    if card_num.isdigit() and printed_total > 0 and int(card_num) > printed_total and base < 15.0:
        base = 22.0

    if variant_kind == "1st Edition":
        return round(base * 3.5, 2)
    if variant_kind == "Reverse Holo":
        return round(max(0.35, base * 1.6), 2)
    if variant_kind == "Master Ball":
        return round(max(12.0, base * 25.0), 2)
    return round(base, 2)


def build_english_sets() -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    tmp_dir = Path(tempfile.mkdtemp(prefix="pkmn_tcg_"))
    try:
        print("Stage 1: Cloning PokemonTCG/pokemon-tcg-data (shallow)...")
        subprocess.run(
            ["git", "clone", "--depth", "1", "https://github.com/PokemonTCG/pokemon-tcg-data.git", str(tmp_dir)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

        sets_raw = json.loads((tmp_dir / "sets" / "en.json").read_text(encoding="utf-8"))
        sets_raw.sort(key=lambda s: s.get("releaseDate", ""), reverse=True)

        set_metas: list[dict[str, Any]] = []
        cards_by_set: dict[str, list[dict[str, Any]]] = {}
        total_gm_cards = 0

        for s in sets_raw:
            sid = s["id"]
            cards_file = tmp_dir / "cards" / "en" / f"{sid}.json"
            if not cards_file.is_file():
                continue
            cards_raw = json.loads(cards_file.read_text(encoding="utf-8"))
            if not cards_raw:
                continue

            era = s.get("series", "Other")
            set_name = s.get("name", sid)
            printed_total = int(s.get("printedTotal") or s.get("total") or len(cards_raw))
            release_date = s.get("releaseDate", "")
            accent, accent_soft, accent_text, emoji = ERA_COLORS.get(era, ERA_COLORS["Other"])
            col_id = f"pkmn-{sid}"

            has_first_ed = sid in WOTC_FIRST_ED_SETS
            has_rev_holo = era in REVERSE_HOLO_ERAS and "promo" not in set_name.lower() and "gallery" not in set_name.lower()
            has_master_ball = sid == "sv8pt5"

            gm_cards: list[dict[str, Any]] = []
            set_est_total = 0.0

            for c in cards_raw:
                cid = c["id"]
                num = str(c.get("number", ""))
                cname = c.get("name", cid)
                tcg_rarity = c.get("rarity", "Common")
                app_rarity = map_app_rarity(tcg_rarity, num, printed_total)
                imgs = c.get("images") or {}
                img_url = imgs.get("small") or imgs.get("large") or ""
                if not img_url:
                    continue

                display_num = f"#{num.zfill(3)}" if num.isdigit() else f"#{num}"
                series_lbl = f"{set_name} · {tcg_rarity}"

                base_price = estimate_card_price(tcg_rarity, era, "Standard", num, printed_total)
                gm_cards.append({
                    "id": f"pkmn-{cid}",
                    "collectionId": col_id,
                    "name": f"{display_num} {cname}",
                    "series": series_lbl,
                    "rarity": app_rarity,
                    "image": img_url,
                    "price": base_price,
                })
                set_est_total += base_price

                if has_first_ed:
                    p1 = estimate_card_price(tcg_rarity, era, "1st Edition", num, printed_total)
                    gm_cards.append({
                        "id": f"pkmn-{cid}-1ed",
                        "collectionId": col_id,
                        "name": f"{display_num} {cname} (1st Ed.)",
                        "series": f"{set_name} · 1st Edition",
                        "rarity": "Secret" if app_rarity == "Secret" else "Special",
                        "image": img_url,
                        "price": p1,
                    })
                    set_est_total += p1
                elif has_rev_holo and tcg_rarity in REVERSE_ELIGIBLE_RARITIES:
                    pr = estimate_card_price(tcg_rarity, era, "Reverse Holo", num, printed_total)
                    gm_cards.append({
                        "id": f"pkmn-{cid}-rev",
                        "collectionId": col_id,
                        "name": f"{display_num} {cname} (Reverse Holo)",
                        "series": f"{set_name} · Reverse Holo",
                        "rarity": "Regular",
                        "image": img_url,
                        "price": pr,
                    })
                    set_est_total += pr
                    if has_master_ball:
                        pmb = estimate_card_price(tcg_rarity, era, "Master Ball", num, printed_total)
                        gm_cards.append({
                            "id": f"pkmn-{cid}-mb",
                            "collectionId": col_id,
                            "name": f"{display_num} {cname} (Master Ball)",
                            "series": f"{set_name} · Master Ball Reverse",
                            "rarity": "Special",
                            "image": img_url,
                            "price": pmb,
                        })
                        set_est_total += pmb

            cards_by_set[sid] = gm_cards
            total_gm_cards += len(gm_cards)

            logo = (s.get("images") or {}).get("logo") or ""
            symbol = (s.get("images") or {}).get("symbol") or ""
            set_metas.append({
                "id": col_id,
                "setId": sid,
                "name": f"Pokémon TCG · {set_name}",
                "shortName": set_name,
                "era": era,
                "releaseDate": release_date,
                "cardCount": len(cards_raw),
                "grandMasterCount": len(gm_cards),
                "estimatedTotal": round(set_est_total, 2),
                "logo": logo,
                "symbol": symbol,
                "subtitle": f"{era} · {release_date[:4]} · {len(gm_cards)} GM cards",
                "maker": "Pokémon TCG",
                "accent": accent,
                "accentSoft": accent_soft,
                "accentText": accent_text,
                "emoji": emoji,
            })

        print(f"  Generated {len(set_metas)} English Pokémon TCG sets ({total_gm_cards:,} Grand Master cards).")
        return set_metas, cards_by_set
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Stage 2: Simplified Chinese Reward Round (CSV4C) Master Set (PriceCharting)
# ---------------------------------------------------------------------------

def _classify_csv4c_rarity(num: int, name: str) -> tuple[str, str]:
    if 162 <= num <= 165:
        return "UR (Ultra Rare)", "Secret"
    if 153 <= num <= 161:
        return "SAR (Special Art Rare)", "Secret"
    if 138 <= num <= 152:
        return "SR (Super Rare)", "Secret"
    if 130 <= num <= 137:
        return "AR (Art Rare)", "Special"
    if re.search(r"\bex\b", name, re.I):
        return "RR (Double Rare)", "Special"
    return "Main Set", "Regular"


def _parse_pc_price(raw: str) -> float | None:
    if not raw:
        return None
    m = re.search(r"\$?([\d,]+\.\d+|\d+)", raw.replace(",", ""))
    if not m:
        return None
    val = float(m.group(1))
    return round(val, 2) if val > 0 else None


def _norm_pc_name(s: str) -> str:
    s = re.sub(r"\[[^\]]+\]", "", s)
    s = re.sub(r"#\d+.*$", "", s)
    s = s.lower().replace("é", "e").replace("'", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _upgrade_pc_image(uri: str) -> str:
    if not uri or "no-image-available" in uri:
        return ""
    return re.sub(r"/60\.jpg$", "/240.jpg", uri)


def _preserve_existing_csv4c(
    set_metas: list[dict[str, Any]],
    cards_by_set: dict[str, list[dict[str, Any]]],
    reason: str,
) -> None:
    set_id = "csv4c"
    if cards_by_set.get(set_id) and any(s.get("setId") == set_id for s in set_metas):
        print(
            f"  WARN: CSV4C fetch failed ({reason}); keeping existing "
            f"{len(cards_by_set[set_id])} cached CSV4C cards."
        )
        return

    if POKEMON_JSON.exists():
        try:
            existing_metas, existing_cards = load_existing_pokemon_json()
            csv4c_meta = next((s for s in existing_metas if s.get("setId") == set_id), None)
            csv4c_cards = existing_cards.get(set_id, [])
            if csv4c_meta and csv4c_cards:
                cards_by_set[set_id] = csv4c_cards
                set_metas[:] = [s for s in set_metas if s["setId"] != set_id]
                set_metas.append(csv4c_meta)
                set_metas.sort(key=lambda s: s.get("releaseDate", ""), reverse=True)
                print(
                    f"  WARN: CSV4C fetch failed ({reason}); preserved existing "
                    f"{len(csv4c_cards)} CSV4C cards from {POKEMON_JSON.name}."
                )
                return
        except Exception as exc:
            print(f"  WARN: Could not read existing CSV4C from {POKEMON_JSON.name}: {exc}")

    print(f"  WARN: CSV4C fetch failed ({reason}) and no cached CSV4C data was found; skipping CSV4C.")


def merge_csv4c_set(
    set_metas: list[dict[str, Any]],
    cards_by_set: dict[str, list[dict[str, Any]]],
) -> None:
    print("\nStage 2: Fetching Simplified Chinese 'Reward Round' (CSV4C) from PriceCharting...")
    prods: list[dict[str, Any]] = []
    try:
        for cursor in (0, 150, 300):
            url = f"https://www.pricecharting.com/console/pokemon-chinese-csv4c?sort=model-number&cursor={cursor}&format=json"
            req = urllib.request.Request(url, headers={"User-Agent": PC_UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                batch = json.loads(r.read().decode("utf-8")).get("products", [])
            if not batch:
                break
            prods.extend(batch)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        _preserve_existing_csv4c(set_metas, cards_by_set, str(exc))
        return

    if not prods:
        _preserve_existing_csv4c(set_metas, cards_by_set, "empty product list")
        return

    # Build fallback Scarlet & Violet artwork index from in-memory English SV sets
    fallback_imgs: dict[str, str] = {}
    for sid in ("sv4", "sv3", "sv2", "sv1", "sv4pt5", "sv5", "sv6", "sv7", "sv8"):
        for c in cards_by_set.get(sid, []):
            if c["id"].endswith(("-rev", "-mb", "-1ed")):
                continue
            cname = re.sub(r"^#\S+\s+", "", c["name"])
            key = _norm_pc_name(cname)
            if key and key not in fallback_imgs and c.get("image"):
                fallback_imgs[key] = c["image"]

    base_by_num: dict[int, dict[str, Any]] = {}
    pb_by_num: dict[int, dict[str, Any]] = {}
    mb_by_num: dict[int, dict[str, Any]] = {}

    for p in prods:
        if not p.get("isCard"):
            continue
        pname = p.get("productName", "")
        m = re.search(r"#(\d+)", pname)
        if not m:
            continue
        num = int(m.group(1))
        pl = pname.lower()
        if "[master ball]" in pl:
            mb_by_num[num] = p
        elif "[poke ball]" in pl or "[pokeball]" in pl:
            pb_by_num[num] = p
        elif num not in base_by_num:
            base_by_num[num] = p

    set_id = "csv4c"
    col_id = f"pkmn-{set_id}"
    cards_out: list[dict[str, Any]] = []
    est_total = 0.0
    priced_real = 0

    for num in sorted(base_by_num.keys()):
        p = base_by_num[num]
        raw_name = re.sub(r"\s*#\d+.*$", "", p["productName"]).strip()
        clean_name = re.sub(r"\bEx\b", "ex", raw_name)
        tcg_rarity, app_rarity = _classify_csv4c_rarity(num, clean_name)
        display_num = f"#{str(num).zfill(3)}"

        img = _upgrade_pc_image(p.get("imageUri", "")) or fallback_imgs.get(_norm_pc_name(clean_name), "")
        pc_price = _parse_pc_price(p.get("price1", ""))
        if pc_price is not None:
            price = pc_price
            priced_real += 1
        else:
            price = 1.50 if "RR" in tcg_rarity else 0.25

        pc_url = (
            f"https://www.pricecharting.com/game/pokemon-chinese-csv4c/{p['id']}"
            if p.get("id")
            else "https://www.pricecharting.com/console/pokemon-chinese-csv4c"
        )
        cards_out.append({
            "id": f"pkmn-{set_id}-{num}",
            "collectionId": col_id,
            "name": f"{display_num} {clean_name}",
            "series": f"Reward Round (CSV4C) · {tcg_rarity}",
            "rarity": app_rarity,
            "image": img,
            "sourceUrl": pc_url,
            "imageSourceUrl": img,
            "priceSourceUrl": pc_url,
            "price": price,
        })
        est_total += price

        if num <= 129 and "RR" not in tcg_rarity:
            pb_prod = pb_by_num.get(num)
            pb_img = _upgrade_pc_image(pb_prod.get("imageUri", "")) if pb_prod else ""
            pb_price = _parse_pc_price(pb_prod.get("price1", "")) if pb_prod else None
            if pb_price is not None:
                priced_real += 1
            else:
                pb_price = 1.00
            cards_out.append({
                "id": f"pkmn-{set_id}-{num}-pb",
                "collectionId": col_id,
                "name": f"{display_num} {clean_name} (Poké Ball)",
                "series": "Reward Round (CSV4C) · Poké Ball Reverse",
                "rarity": "Regular",
                "image": pb_img or img,
                "price": pb_price,
            })
            est_total += pb_price

            mb_prod = mb_by_num.get(num)
            mb_img = _upgrade_pc_image(mb_prod.get("imageUri", "")) if mb_prod else ""
            mb_price = _parse_pc_price(mb_prod.get("price1", "")) if mb_prod else None
            if mb_price is not None:
                priced_real += 1
            else:
                mb_price = 4.50
            cards_out.append({
                "id": f"pkmn-{set_id}-{num}-mb",
                "collectionId": col_id,
                "name": f"{display_num} {clean_name} (Master Ball)",
                "series": "Reward Round (CSV4C) · Master Ball Reverse",
                "rarity": "Special",
                "image": mb_img or img,
                "price": mb_price,
            })
            est_total += mb_price

    logo_img = _upgrade_pc_image(base_by_num[158].get("imageUri", "")) if 158 in base_by_num else ""
    new_meta = {
        "id": col_id,
        "setId": set_id,
        "name": "Pokémon TCG · Reward Round (CSV4C · Simplified Chinese)",
        "shortName": "Reward Round (CN)",
        "era": "Simplified Chinese",
        "releaseDate": "2025/07/18",
        "cardCount": len(base_by_num),
        "grandMasterCount": len(cards_out),
        "estimatedTotal": round(est_total, 2),
        "logo": logo_img,
        "symbol": "",
        "subtitle": f"Simplified Chinese (嘉奖回合) · 2025 · {len(cards_out)} Master cards",
        "maker": "Pokémon TCG (CN)",
        "accent": "#C83E3B",
        "accentSoft": "#FDECEB",
        "accentText": "#871F1D",
        "emoji": "🧧",
    }

    cards_by_set[set_id] = cards_out
    set_metas[:] = [s for s in set_metas if s["setId"] != set_id]
    set_metas.append(new_meta)
    set_metas.sort(key=lambda s: s.get("releaseDate", ""), reverse=True)
    print(f"  Merged CSV4C: {len(cards_out)} Master Set cards, est. ${est_total:,.2f} ({priced_real} live PriceCharting prices).")


# ---------------------------------------------------------------------------
# Stage 3: Real TCGplayer Market Prices via TCGCSV
# ---------------------------------------------------------------------------

def _fetch_tcgcsv_json(url: str, retries: int = 3) -> Any:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": TCGCSV_UA})
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(0.5 * (attempt + 1))
    return None


def _norm_text(s: str) -> str:
    s = s.lower().replace("é", "e").replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _norm_card_num(raw: str) -> str:
    s = (raw or "").strip().split("/")[0].strip().lower()
    m = re.match(r"^([a-z]*)0*(\d+)([a-z]*)$", s)
    if m:
        return f"{m.group(1)}{int(m.group(2))}{m.group(3)}"
    return re.sub(r"[^a-z0-9]", "", s)


def _best_price(pr: dict[str, Any]) -> float | None:
    for key in ("marketPrice", "midPrice", "lowPrice"):
        v = pr.get(key)
        if isinstance(v, (int, float)) and v > 0:
            return round(float(v), 2)
    return None


def _pick_group_for_set(
    set_meta: dict[str, Any],
    groups_by_norm: dict[str, dict[str, Any]],
    all_groups: list[dict[str, Any]],
) -> dict[str, Any] | None:
    sid = set_meta["setId"]
    for candidate in EXACT_GROUP_OVERRIDES.get(sid, []):
        g = groups_by_norm.get(_norm_text(candidate))
        if g:
            return g

    sn = _norm_text(set_meta["shortName"])
    if sn in groups_by_norm:
        return groups_by_norm[sn]

    for g in all_groups:
        stripped = re.sub(r"^(?:SV\d*|SWSH\d*|ME\d*|XY|SM)\s*[:\-]\s*", "", g["name"], flags=re.I)
        if _norm_text(stripped) == sn:
            return g

    if "mcdonald" in sn:
        year = set_meta["releaseDate"][:4]
        for g in all_groups:
            gn = _norm_text(g["name"])
            if "mcdonald" in gn and year and year in gn:
                return g

    m_pop = re.match(r"pop series (\d+)", sn)
    if m_pop:
        num = m_pop.group(1)
        for g in all_groups:
            if _norm_text(g["name"]) == f"pop series {num}":
                return g

    sn_tokens = set(sn.split())
    if len(sn_tokens) >= 2:
        best_g = None
        best_score = 0.0
        for g in all_groups:
            gt = set(_norm_text(g["name"]).split())
            if not gt:
                continue
            score = len(sn_tokens & gt) / max(len(sn_tokens), len(gt))
            if score > best_score and score >= 0.72:
                best_score = score
                best_g = g
        if best_g:
            return best_g

    return None


def _fetch_group_bundle(group_id: int) -> tuple[int, list[dict[str, Any]], list[dict[str, Any]]]:
    prods = _fetch_tcgcsv_json(f"{TCGCSV_BASE_URL}/{group_id}/products")["results"]
    prices = _fetch_tcgcsv_json(f"{TCGCSV_BASE_URL}/{group_id}/prices")["results"]
    return group_id, prods, prices


def _build_group_price_index(
    prods: list[dict[str, Any]], prices: list[dict[str, Any]]
) -> dict[str, dict[str, float]]:
    prices_by_pid: dict[int, list[dict[str, Any]]] = {}
    for pr in prices:
        prices_by_pid.setdefault(pr["productId"], []).append(pr)

    index: dict[str, dict[str, float]] = {}
    for p in prods:
        p_prices = prices_by_pid.get(p["productId"])
        if not p_prices:
            continue
        ext = {ed.get("name"): ed.get("value") for ed in p.get("extendedData", [])}
        raw_num = ext.get("Number")
        if not raw_num:
            continue

        pname = p.get("name", "")
        pname_l = pname.lower()
        is_master_ball = "master ball" in pname_l
        if "poke ball" in pname_l or "pokeball" in pname_l or any(
            k in pname_l
            for k in ("staff", "prerelease", "league", "cosmos", "cracked ice", "build & battle", "stamped", "prize pack", "world championship")
        ):
            continue

        n_num = _norm_card_num(str(raw_num))
        n_name = _norm_text(re.sub(r"\([^)]*\)", "", pname))

        subtype_map: dict[str, float] = {}
        for pr in p_prices:
            val = _best_price(pr)
            if val is None:
                continue
            st = (pr.get("subTypeName") or "Normal").lower()
            if "1st edition" in st:
                if "holo" in st or "1st" not in subtype_map:
                    subtype_map["1st"] = val
            elif "reverse" in st:
                subtype_map["rev"] = val
            elif "holofoil" in st:
                if "unlimited" in st or "holo" not in subtype_map:
                    subtype_map["holo"] = val
            else:
                if "unlimited" in st or "normal" not in subtype_map:
                    subtype_map["normal"] = val

        if not subtype_map:
            continue

        if is_master_ball:
            mb_val = subtype_map.get("holo") or subtype_map.get("rev") or subtype_map.get("normal")
            if mb_val is not None:
                index.setdefault(f"mb:{n_num}", {})["mb"] = mb_val
                index.setdefault(f"mbname:{n_name}", {})["mb"] = mb_val
        else:
            slot = index.setdefault(f"num:{n_num}", {})
            for k, v in subtype_map.items():
                slot.setdefault(k, v)
            nslot = index.setdefault(f"name:{n_name}", {})
            for k, v in subtype_map.items():
                nslot.setdefault(k, v)

    return index


def apply_tcgplayer_prices(
    set_metas: list[dict[str, Any]],
    cards_by_set: dict[str, list[dict[str, Any]]],
) -> None:
    print("\nStage 3: Fetching TCGplayer Pokémon market prices from tcgcsv.com...")
    all_groups = _fetch_tcgcsv_json(f"{TCGCSV_BASE_URL}/groups")["results"]
    groups_by_norm = {_norm_text(g["name"]): g for g in all_groups}

    set_to_gid: dict[str, int] = {}
    for sm in set_metas:
        if sm["setId"] == "csv4c":
            continue
        g = _pick_group_for_set(sm, groups_by_norm, all_groups)
        if g:
            set_to_gid[sm["setId"]] = g["groupId"]

    shadowless_g = groups_by_norm.get(_norm_text("Base Set (Shadowless)"))
    shadowless_gid = shadowless_g["groupId"] if shadowless_g else None

    unique_gids = set(set_to_gid.values())
    if shadowless_gid:
        unique_gids.add(shadowless_gid)

    print(f"  Matched {len(set_to_gid)}/{len(set_metas)} sets to {len(unique_gids)} TCGplayer groups.")

    group_indices: dict[int, dict[str, dict[str, float]]] = {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        futs = {pool.submit(_fetch_group_bundle, gid): gid for gid in sorted(unique_gids)}
        done = 0
        for fut in as_completed(futs):
            gid = futs[fut]
            try:
                _, prods, prices = fut.result()
                group_indices[gid] = _build_group_price_index(prods, prices)
            except Exception as exc:
                print(f"  WARN: group {gid} failed: {exc}")
            done += 1
            if done % 30 == 0 or done == len(unique_gids):
                print(f"  Fetched {done}/{len(unique_gids)} groups...")

    shadowless_index = group_indices.get(shadowless_gid, {}) if shadowless_gid else {}

    total_cards = 0
    matched_cards = 0

    for sm in set_metas:
        sid = sm["setId"]
        cards = cards_by_set.get(sid)
        if not cards or sid == "csv4c":
            continue
        gid = set_to_gid.get(sid)
        gidx = group_indices.get(gid, {}) if gid else {}

        set_total = 0.0
        for card in cards:
            total_cards += 1
            cid = card["id"]
            cname = card["name"]
            m_num = re.match(r"^#([^\s]+)\s+(.*)$", cname)
            raw_num = m_num.group(1) if m_num else ""
            clean_name = re.sub(r"\s*\((?:1st Ed\.|Reverse Holo|Master Ball)\)\s*$", "", m_num.group(2) if m_num else cname)
            n_num = _norm_card_num(raw_num)
            n_name = _norm_text(clean_name)

            new_price: float | None = None
            if cid.endswith("-mb"):
                slot = gidx.get(f"mb:{n_num}") or gidx.get(f"mbname:{n_name}")
                if slot:
                    new_price = slot.get("mb")
            elif cid.endswith("-1ed"):
                src_idx = shadowless_index if sid == "base1" else gidx
                slot = src_idx.get(f"num:{n_num}") or src_idx.get(f"name:{n_name}")
                if slot:
                    new_price = slot.get("1st")
            elif cid.endswith("-rev"):
                slot = gidx.get(f"num:{n_num}") or gidx.get(f"name:{n_name}")
                if slot:
                    new_price = slot.get("rev")
            else:
                slot = gidx.get(f"num:{n_num}") or gidx.get(f"name:{n_name}")
                if slot:
                    series_l = card.get("series", "").lower()
                    wants_holo = any(
                        k in series_l
                        for k in (
                            "holo", "secret", "ultra", "illustration", "hyper",
                            "double rare", "ace spec", "vmax", "vstar", "gx",
                            "ex", "radiant", "shining", "shiny", "rainbow", "prime", "legend",
                        )
                    )
                    if wants_holo:
                        new_price = slot.get("holo") or slot.get("normal") or slot.get("rev")
                    else:
                        new_price = slot.get("normal") or slot.get("holo") or slot.get("rev")

            if new_price is not None and new_price > 0:
                card["price"] = round(new_price, 2)
                matched_cards += 1

            set_total += float(card.get("price") or 0)

        sm["estimatedTotal"] = round(set_total, 2)

    pct = (matched_cards / total_cards * 100) if total_cards else 0
    print(f"  Updated {matched_cards:,}/{total_cards:,} cards ({pct:.1f}%) with real TCGplayer market prices.")


# ---------------------------------------------------------------------------
# Load / Save unified public/data/pokemon-tcg.json
# ---------------------------------------------------------------------------

def load_existing_pokemon_json() -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    data = json.loads(POKEMON_JSON.read_text(encoding="utf-8"))
    set_metas: list[dict[str, Any]] = data["collections"]
    cards_by_set: dict[str, list[dict[str, Any]]] = {}
    for card in data["items"]:
        sid = card["collectionId"].removeprefix("pkmn-")
        cards_by_set.setdefault(sid, []).append(card)
    return set_metas, cards_by_set


def save_pokemon_json(
    set_metas: list[dict[str, Any]],
    cards_by_set: dict[str, list[dict[str, Any]]],
) -> None:
    all_cards: list[dict[str, Any]] = []
    for sm in set_metas:
        all_cards.extend(cards_by_set.get(sm["setId"], []))

    payload = {"collections": set_metas, "items": all_cards}
    POKEMON_JSON.write_text(
        json.dumps(payload, separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8",
    )
    print(
        f"\nWrote {POKEMON_JSON.name}: {len(set_metas)} sets, {len(all_cards):,} cards "
        f"({POKEMON_JSON.stat().st_size / 1024 / 1024:.2f} MB)"
    )


def refresh_prices() -> None:
    """Refresh TCGplayer + CSV4C market prices in-place inside public/data/pokemon-tcg.json."""
    set_metas, cards_by_set = load_existing_pokemon_json()
    apply_tcgplayer_prices(set_metas, cards_by_set)
    merge_csv4c_set(set_metas, cards_by_set)
    save_pokemon_json(set_metas, cards_by_set)


def main() -> None:
    parser = argparse.ArgumentParser(description="Unified Pokémon TCG catalog & price fetcher.")
    parser.add_argument("--prices-only", action="store_true", help="Only refresh TCGplayer & CSV4C prices in-place.")
    parser.add_argument("--skip-csv4c", action="store_true", help="Skip Simplified Chinese CSV4C set.")
    parser.add_argument("--skip-prices", action="store_true", help="Skip TCGplayer market price lookup.")
    args = parser.parse_args()

    if args.prices_only:
        refresh_prices()
        return

    set_metas, cards_by_set = build_english_sets()
    if not args.skip_csv4c:
        merge_csv4c_set(set_metas, cards_by_set)
    if not args.skip_prices:
        apply_tcgplayer_prices(set_metas, cards_by_set)
    save_pokemon_json(set_metas, cards_by_set)


if __name__ == "__main__":
    main()
