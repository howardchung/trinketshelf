#!/usr/bin/env python3
"""Fetch accurate USD pricing data for all TrinketShelf catalog items and Pokémon TCG cards.

1. Non-Pokémon shelves: reads per-variant prices from public Shopify product feeds
   (toysez.com, arttoyfamilia.com, babycubby.com, pacifierkids.com, faoschwarz.com,
   store.kobeejapan.net), strictly separating Secret, Robby Angel, Lucky, and Regular
   variants, and writes src/data/prices.ts.
2. Pokémon TCG shelf: fetches real TCGplayer Market Prices (via tcgcsv.com) for all
   English sets & Grand Master variants, updating public/data/pokemon/*.json and
   src/data/pokemonSets.ts.

Usage:
  python3 scripts/fetch_prices.py                # Refresh all shelves + Pokémon TCG
  python3 scripts/fetch_prices.py --pokemon-only # Refresh Pokémon TCGplayer prices only
  python3 scripts/fetch_prices.py --skip-pokemon # Refresh non-Pokémon shelves only
"""


from __future__ import annotations

import argparse
import json
import re
import urllib.parse

from common import PROJECT_ROOT, fetch_json
import fetch_pokemon_csv4c
import fetch_pokemon_prices
from fetch_sylvanian_families import SYLVANIAN_YEARS

PUBLIC_DATA_DIR = PROJECT_ROOT / "public" / "data"

CATALOG_FILES = [
    PUBLIC_DATA_DIR / "sonny-angel.json",
    PUBLIC_DATA_DIR / "tinytiny.json",
    PUBLIC_DATA_DIR / "skullpanda.json",
    PUBLIC_DATA_DIR / "zsiga.json",
    PUBLIC_DATA_DIR / "sylvanian-families.json",
    PUBLIC_DATA_DIR / "jellycat.json",
]

ITEM_RE = re.compile(
    r'\{\s*"?id"?:\s*[\'"]([^\'"]+)[\'"],\s*"?collectionId"?:\s*[\'"]([^\'"]+)[\'"],\s*'
    r'"?name"?:\s*[\'"]([^\'"]+)[\'"],\s*"?series"?:\s*[\'"]([^\'"]+)[\'"],\s*'
    r'"?rarity"?:\s*[\'"]([^\'"]+)[\'"]',
    re.S,
)

STOP = {
    "sonny", "angel", "series", "blind", "box", "bag", "mini", "figure", "edition",
    "confirmed", "style", "limited", "the", "of", "in", "and", "with", "plush",
    "toy", "by", "jellycat", "pop", "mart", "sylvanian", "families", "calico", "critters",
    "secret", "hidden", "super",
}

CITY_EXCLUSIVE_PRICES = {
    "jc-animals-briggs-beaver": 48.0,
    "jc-amuseables-amuseables-maple-leaf": 42.0,
    "jc-amuseables-amuseables-fran-pancakes": 55.0,
    "jc-amuseables-amuseables-rene-waffle": 55.0,
    "jc-animals-strutton-pigeon": 58.0,
    "jc-amuseables-amuseables-bubbeca-milkshake": 55.0,
    "jc-amuseables-amuseables-rustic-fries": 45.0,
    "jc-amuseables-amuseables-mckenna-burger": 50.0,
    "jc-amuseables-amuseables-crember-cheesecake": 55.0,
    "jc-amuseables-amuseables-pralinda-paris-brest": 58.0,
    "jc-amuseables-amuseables-scrump-de-chouquettes": 55.0,
    "jc-amuseables-amuseables-aeree-raspberry-souffl": 55.0,
    "jc-animals-lily-fish": 55.0,
    "jc-amuseables-amuseables-dot-and-peggy-mushy-peas": 48.0,
    "jc-animals-leicester-pigeon": 58.0,
    "jc-amuseables-amuseables-melbie-peach-cake": 65.0,
    "jc-amuseables-amuseables-vividdy-teapot": 68.0,
    "jc-amuseables-amuseables-berrity-latte": 60.0,
    "jc-bears-leola-bear-with-strawberry-cake": 72.0,
}


def toks(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - STOP


def make_entry(
    label: str,
    price: float,
    url: str | None = None,
    image: str | None = None,
    created_at: str | None = None,
) -> dict:
    ll = label.lower()
    is_robby = "robby" in ll
    is_secret = is_robby or any(
        k in ll for k in ("secret", "hidden", "1/144", "2/144", "1/72", "2/96", "1/96", "1/24")
    )
    is_lucky = "lucky" in ll and "lucky cat" not in ll and "good luck" not in ll
    return {
        "label": label,
        "toks": toks(label),
        "price": round(price, 2),
        "url": url,
        "image": image,
        "created_at": created_at,
        "is_secret": is_secret,
        "is_robby": is_robby,
        "is_lucky": is_lucky,
    }


def extract_product_entries(
    products: list[dict], fx: float = 1.0, store_origin: str | None = None
) -> list[dict]:
    entries: list[dict] = []
    for p in products:
        title = p.get("title", "")
        tl = title.lower()
        if any(skip in tl for skip in ("complete set", "full set", "whole set", "full case", "16 bags", "assorted")):
            continue
        handle = p.get("handle")
        prod_url = (
            f"{store_origin}/products/{urllib.parse.quote(str(handle))}"
            if (store_origin and handle)
            else None
        )
        imgs = p.get("images") or []
        img_by_id = {im["id"]: im["src"] for im in imgs if im.get("id") and im.get("src")}
        fallback_img = imgs[0].get("src") if imgs else None
        created_at = (p.get("created_at") or "")[:10] or None
        variants = p.get("variants") or []
        if len(variants) == 1:
            try:
                price = round(float(variants[0].get("price", 0)) * fx, 2)
                if 2.0 <= price <= 5000.0:
                    entries.append(make_entry(title, price, prod_url, fallback_img, created_at))
            except Exception:
                pass
        else:
            for v in variants:
                vt = v.get("title", "")
                vtl = vt.lower()
                if vtl == "default title" or any(
                    skip in vtl for skip in ("full set", "fullset", "whole set", "confirmed figures", "sealed", "blind box", "single box")
                ):
                    continue
                try:
                    price = round(float(v.get("price", 0)) * fx, 2)
                    if 2.0 <= price <= 5000.0:
                        vid = v.get("id")
                        var_url = f"{prod_url}?variant={vid}" if (prod_url and vid) else prod_url
                        vimg = (v.get("featured_image") or {}).get("src") or img_by_id.get(v.get("image_id")) or fallback_img
                        entries.append(make_entry(f"{title} {vt}", price, var_url, vimg, created_at))
                except Exception:
                    pass
    return entries


def fetch_store_prices(base_url: str, max_pages: int = 5, fx: float = 1.0) -> list[dict]:
    parsed = urllib.parse.urlparse(base_url)
    store_origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else None
    products: list[dict] = []
    for page in range(1, max_pages + 1):
        try:
            batch = fetch_json(base_url.format(page)).get("products", [])
            if not batch:
                break
            products.extend(batch)
        except Exception:
            break
    return extract_product_entries(products, fx=fx, store_origin=store_origin)


def fetch_atf_tinytiny_prices() -> list[dict]:
    products: list[dict] = []
    try:
        sugg = fetch_json(
            "https://arttoyfamilia.com/search/suggest.json?q=tinytiny&resources[type]=product&resources[limit]=25"
        )
        for p in sugg.get("resources", {}).get("results", {}).get("products", []):
            if "tinytiny" not in p.get("title", "").lower():
                continue
            handle = urllib.parse.quote(p["handle"])
            pj = fetch_json(f"https://arttoyfamilia.com/products/{handle}.json")["product"]
            products.append(pj)
    except Exception:
        pass
    return extract_product_entries(products, store_origin="https://arttoyfamilia.com")


def baseline_price(col_id: str, name: str, series: str, rarity: str) -> float:
    nl = name.lower()
    sl = series.lower()

    if col_id.startswith("sonny-"):
        if "robby" in nl:
            return 135.0
        if rarity == "Secret":
            return 115.0
        if rarity == "Lucky":
            return 48.0
        if col_id.startswith("sonny-art-"):
            return 34.0
        if col_id.startswith("sonny-spc-"):
            return 28.0
        if col_id.startswith("sonny-vin-"):
            return 24.0
        if col_id.startswith("sonny-unr-"):
            return 18.0
        if col_id.startswith("sonny-hip-"):
            return 14.5
        if col_id.startswith("sonny-lim-"):
            return 16.0
        return 13.75

    if col_id.startswith("sp-"):
        if rarity == "Secret":
            return 145.0
        if col_id.startswith("sp-plush-"):
            return 27.99
        return 16.99

    if col_id.startswith("tinytiny-"):
        if rarity == "Secret":
            return 135.0
        if col_id == "tinytiny-standalone":
            return 38.0
        return 16.99

    if col_id.startswith("zs-"):
        if rarity == "Secret":
            return 130.0
        if "plush" in sl:
            return 24.99
        if col_id == "zs-standalone":
            return 38.0
        return 16.99

    if col_id.startswith("jc-"):
        if col_id == "jc-bag-charms":
            return 25.0
        if col_id == "jc-dragons":
            return 65.0
        if col_id == "jc-bears":
            return 38.0
        if col_id == "jc-smudge":
            return 35.0
        if col_id in ("jc-bashful-bunnies", "jc-blossom-bunnies"):
            return 30.0
        if col_id == "jc-amuseables":
            return 32.0
        return 34.0

    if col_id.startswith(("cc-", "sf-")):
        if rarity == "Secret":
            return 28.0
        if col_id.startswith("sf-box-") or "friends" in sl:
            return 9.99
        return 6.99

    return 15.0


def match_live_price(pool: list[dict], name: str, series: str, rarity: str) -> tuple[float, str | None, str | None] | None:
    is_robby = "robby" in name.lower()
    is_secret = rarity == "Secret"
    is_lucky = rarity == "Lucky"

    nt = toks(name)
    st = toks(series)
    if not nt and not st:
        return None

    best_score = 0.0
    best_price: float | None = None
    best_url: str | None = None
    best_image: str | None = None

    for entry in pool:
        # Strict rarity/robby separation so Secrets NEVER match regular-figure prices
        if is_robby != entry["is_robby"]:
            continue
        if is_secret != entry["is_secret"]:
            continue
        if is_lucky != entry["is_lucky"]:
            continue

        ptoks = entry["toks"]
        n_hit = len(nt & ptoks)
        s_hit = len(st & ptoks)
        n_ratio = (n_hit / len(nt)) if nt else 0.0
        s_ratio = (s_hit / len(st)) if st else 0.0

        if is_secret:
            # For secrets/robbys, strong series match is primary (names vary slightly across stores)
            if s_hit == 0 or s_ratio < 0.5:
                continue
            score = s_ratio * 12.0 + s_hit * 2.5 + n_ratio * 8.0 + n_hit * 2.0
            # Refined Regular-series Robbys have a pedestal base; avoid matching unrefined
            # color-coded listings (e.g. "White Robby", "Purple Robby", "Blackish Green Robby", "Brown Robby")
            if is_robby and "unrefined" not in series.lower() and not any(y in series for y in ("2011", "2012", "2013", "2014", "2015", "2016", "2017", "2018")):
                unrefined_color_toks = {"white", "purple", "blackish", "brown"}
                if ptoks & unrefined_color_toks:
                    score -= 6.0
                if "2019" in ptoks:
                    score += 1.5
            min_thresh = 13.0
        else:
            if n_hit == 0 or n_ratio < 0.6:
                continue
            score = n_ratio * 10.0 + n_hit * 2.0 + s_ratio * 6.0 + s_hit
            min_thresh = 13.5

        if score > best_score:
            best_score = score
            best_price = entry["price"]
            best_url = entry.get("url")
            best_image = entry.get("image")

    if best_price is not None and best_score >= (13.0 if is_secret else 13.5):
        return (best_price, best_url, best_image)
    return None


def main() -> None:
    print("Fetching live per-variant USD prices from public collector & retail feeds...")
    pools = {
        "sonny": (
            fetch_store_prices("https://toysez.com/collections/sonny-angel/products.json?limit=250&page={}", 5)
            + fetch_store_prices("https://ri-son.com/collections/sonny-angel/products.json?limit=250&page={}", 3)
            + fetch_store_prices("https://arttoyfamilia.com/collections/sonny-angel/products.json?limit=250&page={}", 3)
            + fetch_store_prices("https://gurashies.com/collections/sonny-angel/products.json?limit=250&page={}", 3)
        ),
        "skullpanda": (
            fetch_store_prices("https://arttoyfamilia.com/collections/skullpanda/products.json?limit=250&page={}", 3)
            + fetch_store_prices("https://toysez.com/collections/skullpanda/products.json?limit=250&page={}", 4)
        ),
        "tinytiny": (
            fetch_atf_tinytiny_prices()
            + fetch_store_prices("https://toysez.com/collections/tinytiny/products.json?limit=250&page={}", 3)
        ),
        "zsiga": (
            fetch_store_prices("https://arttoyfamilia.com/collections/zsiga/products.json?limit=250&page={}", 2)
            + fetch_store_prices("https://toysez.com/collections/zsiga/products.json?limit=250&page={}", 3)
        ),
        "jellycat": (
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
        ),
        "sylvanian": fetch_store_prices("https://store.kobeejapan.net/collections/blind-bag/products.json?limit=250&page={}", 3),
    }
    for k, v in pools.items():
        sec_n = sum(1 for e in v if e["is_secret"])
        print(f"  {k:12s}: {len(v)} variant prices ({sec_n} secret/robby)")

    prices: dict[str, float] = {}
    estimated_ids: list[str] = []
    live_matched = 0
    secret_live = 0
    secret_total = 0
    total = 0

    for path in CATALOG_FILES:
        data = json.loads(path.read_text(encoding="utf-8"))
        file_items = []
        for k, v in data.items():
            if k.lower().endswith("items") and isinstance(v, list):
                file_items.extend(v)
        f_live = 0
        f_base = 0
        f_url_updated = 0
        for it in file_items:
            iid = it["id"]
            col_id = it["collectionId"]
            name = it["name"]
            series = it["series"]
            rarity = it["rarity"]
            total += 1
            if rarity == "Secret":
                secret_total += 1
            if iid in CITY_EXCLUSIVE_PRICES:
                prices[iid] = CITY_EXCLUSIVE_PRICES[iid]
                f_live += 1
                live_matched += 1
                continue

            if col_id.startswith("sonny-"):
                pool = pools["sonny"]
            elif col_id.startswith("sp-"):
                pool = pools["skullpanda"]
            elif col_id.startswith("tinytiny-"):
                pool = pools["tinytiny"]
            elif col_id.startswith("zs-"):
                pool = pools["zsiga"]
            elif col_id.startswith("jc-"):
                pool = pools["jellycat"]
            else:
                pool = pools["sylvanian"]

            matched = match_live_price(pool, name, series, rarity)
            if matched is not None:
                matched_price, matched_url, matched_img = matched
                prices[iid] = matched_price
                if matched_url and it.get("priceSourceUrl") != matched_url:
                    it["priceSourceUrl"] = matched_url
                    f_url_updated += 1
                if matched_url and not it.get("sourceUrl"):
                    it["sourceUrl"] = matched_url.split("?")[0]
                    f_url_updated += 1
                if matched_img and not it.get("imageSourceUrl"):
                    it["imageSourceUrl"] = matched_img
                    f_url_updated += 1
                live_matched += 1
                f_live += 1
                if rarity == "Secret":
                    secret_live += 1
            else:
                prices[iid] = baseline_price(col_id, name, series, rarity)
                estimated_ids.append(iid)
                f_base += 1
                # Ensure canonical sourceUrl / priceSourceUrl fallbacks if missing
                if not it.get("sourceUrl"):
                    if col_id.startswith("jc-"):
                        it["sourceUrl"] = (
                            "https://jellycat-crew.fandom.com/wiki/Master_List"
                            if it.get("image", "").endswith(".svg")
                            else "https://us.jellycat.com/"
                        )
                    elif col_id.startswith("sf-"):
                        it["sourceUrl"] = (
                            "https://sylvanianfamilies.fandom.com/wiki/Baby_Series_Blind_Bags"
                            if it.get("image", "").endswith(".svg")
                            else "https://store.kobeejapan.net/collections/blind-bag"
                        )
                    elif col_id.startswith("sp-"):
                        it["sourceUrl"] = "https://arttoyfamilia.com/collections/skullpanda"
                    elif col_id.startswith("zs-"):
                        it["sourceUrl"] = "https://arttoyfamilia.com/collections/zsiga"
                    elif col_id.startswith("tinytiny-"):
                        it["sourceUrl"] = "https://arttoyfamilia.com/collections/tinytiny"
                    if it.get("sourceUrl"):
                        f_url_updated += 1
                if not it.get("priceSourceUrl"):
                    if col_id.startswith("sonny-"):
                        it["priceSourceUrl"] = "https://toysez.com/collections/sonny-angel"
                    elif col_id.startswith("jc-"):
                        it["priceSourceUrl"] = "https://us.jellycat.com/"
                    elif col_id.startswith("sf-"):
                        it["priceSourceUrl"] = "https://store.kobeejapan.net/collections/blind-bag"
                    elif col_id.startswith("sp-"):
                        it["priceSourceUrl"] = "https://arttoyfamilia.com/collections/skullpanda"
                    elif col_id.startswith("zs-"):
                        it["priceSourceUrl"] = "https://arttoyfamilia.com/collections/zsiga"
                    elif col_id.startswith("tinytiny-"):
                        it["priceSourceUrl"] = "https://arttoyfamilia.com/collections/tinytiny"
                    if it.get("priceSourceUrl"):
                        f_url_updated += 1

        # Fill missing collection releaseDate from known years or matched store created_at dates
        pool_key = {
            "skullpanda.json": "skullpanda",
            "zsiga.json": "zsiga",
            "tinytiny.json": "tinytiny",
        }.get(path.name)
        for c in data.get("collections") or []:
            if c.get("releaseDate"):
                continue
            cid = c["id"]
            if cid in SYLVANIAN_YEARS:
                c["releaseDate"] = SYLVANIAN_YEARS[cid]
                f_url_updated += 1
                continue
            if pool_key and not cid.endswith(("mixed-sets", "standalone", "mixed")):
                ctoks = toks(c.get("shortName") or c["name"])
                best_dt = ""
                best_sc = 0.0
                if ctoks:
                    for entry in pools[pool_key]:
                        dt = entry.get("created_at")
                        ptoks = entry["toks"]
                        if not dt or not ptoks:
                            continue
                        sc = len(ctoks & ptoks) / min(len(ctoks), len(ptoks))
                        if sc > best_sc:
                            best_sc = sc
                            best_dt = dt
                if best_dt and best_sc >= 0.65:
                    c["releaseDate"] = best_dt
                    f_url_updated += 1
                    continue
            m_yr = re.search(r"\b((?:19|20)\d\d)\b", f"{c.get('name', '')} {c.get('subtitle', '')} {cid}")
            if m_yr:
                c["releaseDate"] = m_yr.group(1)
                f_url_updated += 1

        if f_url_updated:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"  {path.name:26s}: {f_live:4d} live | {f_base:4d} baseline | {f_url_updated:4d} product URLs updated")

    out_json = PUBLIC_DATA_DIR / "prices.json"
    out_json.write_text(json.dumps(prices, indent=2) + "\n", encoding="utf-8")
    est_json = PUBLIC_DATA_DIR / "prices-estimated.json"
    est_json.write_text(json.dumps(sorted(estimated_ids), indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_json}: {len(prices)} priced items ({live_matched}/{total} live, {len(estimated_ids)} estimated; Secrets live: {secret_live}/{secret_total})")
    # Spot-check a few famous secrets
    for sid in [
        "tinytiny-prologue-perfect-gift",
        "tinytiny-sugar-therapy-sweetness-generator",
        "sp-series-sound-series-the-equilibrium",
        "sonny-fruit-sprout",
        "sonny-snack-robby",
    ]:
        if sid in prices:
            print(f"  sample secret {sid}: ${prices[sid]}")


def cli() -> None:
    parser = argparse.ArgumentParser(description="Fetch USD prices for TrinketShelf catalog and Pokémon TCG.")
    parser.add_argument("--pokemon-only", action="store_true", help="Only refresh Pokémon TCGplayer prices.")
    parser.add_argument("--skip-pokemon", action="store_true", help="Skip Pokémon TCGplayer prices.")
    args = parser.parse_args()

    if not args.pokemon_only:
        main()
    if not args.skip_pokemon:
        print("\n--- Refreshing Pokémon TCGplayer Market Prices ---")
        fetch_pokemon_prices.main()
        print("\n--- Refreshing Simplified Chinese Reward Round (CSV4C) Prices ---")
        fetch_pokemon_csv4c.main()


if __name__ == "__main__":
    cli()
