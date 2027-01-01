"""Shared helpers for TrinketShelf catalog data-fetching scripts."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import unescape
from io import BytesIO
from pathlib import Path
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
IMAGES_DIR = PROJECT_ROOT / "public" / "images"
PUBLIC_DATA_DIR = PROJECT_ROOT / "public" / "data"
DATA_DIR = PROJECT_ROOT / "src" / "data"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "ignore")


def fetch_json(url: str, timeout: int = 20):
    return json.loads(fetch_text(url, timeout=timeout))


def download_and_normalize_image(
    url: str,
    dest_path: Path,
    size: int = 512,
    inner_size: int = 480,
    quality: int = 88,
    overwrite: bool = False,
) -> Path:
    """Download an image, composite alpha onto pure white, center in a square WebP."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if not overwrite and dest_path.is_file() and dest_path.stat().st_size > 0:
        return dest_path

    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()

    src = Image.open(BytesIO(raw)).convert("RGBA")
    bg = Image.new("RGBA", src.size, (255, 255, 255, 255))
    comp = Image.alpha_composite(bg, src).convert("RGB")

    canvas = Image.new("RGB", (size, size), (255, 255, 255))
    scale = min(inner_size / comp.width, inner_size / comp.height)
    nw, nh = max(1, int(comp.width * scale)), max(1, int(comp.height * scale))
    resized = comp.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas.paste(resized, ((size - nw) // 2, (size - nh) // 2))
    canvas.save(dest_path, "WEBP", quality=quality)
    return dest_path


SKIP_VARIANT_WORDS = (
    "blind box",
    "blindbox",
    "whole set",
    "full set",
    "complete set",
    "sealed fullset",
    "sealed happiness",
    "sealed set",
    "sealed box",
    "assorted",
    "random",
    "display",
    "confirmed figures",
    "confirmed styles",
)

SKIP_POPMART_TITLE_WORDS = (
    "pop bean",
    "phone case",
    "phone charm",
    "magsafe",
    "lanyard",
    "cable",
    "earphone",
    "airpod",
    "fridge magnet",
    "magnet",
    "mini bag",
    "tote",
    "pouch",
    "mirror",
    "keycap",
    "pillow",
    "cushion",
    "blanket",
    "mug",
    "tumbler",
    "cup",
    "coaster",
    "notebook",
    "sticker",
    "badge",
    "brooch",
    "pin",
    "fragrance",
    "perfume",
    "sachet",
    "crystal ball",
    "pendant light",
    "squishy",
    "pop attach",
    "off mode",
    "life is a show",
    "i'm zsiga",
    "wishes come true",
    "perfect ordinary days",
    "dip for fun",
    "addams family",
    "wednesday",
)


def fetch_shopify_products(url: str, timeout: int = 15) -> list[dict]:
    try:
        return fetch_json(url, timeout=timeout).get("products", [])
    except Exception:
        return []


def series_tokens(name: str) -> set[str]:
    s = re.sub(r"[^a-z0-9]+", " ", name.lower())
    stop = {
        "sonny", "angel", "skullpanda", "zsiga", "tinytiny", "smiski", "series", "edition",
        "style", "blind", "box", "the", "of", "and", "mini", "action", "figure",
        "figures", "version", "ver",
    }
    return {w for w in s.split() if len(w) > 1 and w not in stop and not re.fullmatch(r"20\d\d", w)}


def is_existing_series(candidate: str, existing_token_sets: list[set[str]]) -> bool:
    ct = series_tokens(candidate)
    if not ct:
        return True
    for et in existing_token_sets:
        if not et:
            continue
        if len(ct & et) / min(len(ct), len(et)) >= 0.75:
            return True
    return False


def extract_atf_variants(p: dict) -> list[tuple[str, str, float | None]]:
    img_by_id = {im["id"]: im["src"] for im in (p.get("images") or [])}
    fallback_img = (p.get("images") or [{}])[0].get("src")
    out: list[tuple[str, str, float | None]] = []
    for v in p.get("variants") or []:
        vt = (v.get("title") or "").strip()
        vtl = vt.lower()
        if any(bad in vtl for bad in SKIP_VARIANT_WORDS):
            continue
        img = (v.get("featured_image") or {}).get("src") or img_by_id.get(v.get("image_id")) or fallback_img
        if not img:
            continue
        price = None
        try:
            pv = float(v.get("price") or 0)
            if pv > 0:
                price = round(pv, 2)
        except Exception:
            pass
        out.append((vt, img, price))
    return out


def sync_popmart_shelf(
    shelf_slug: str,
    json_name: str,
    id_prefix: str,
    shelf_label: str,
    accent: str = "#7C65B8",
    accent_soft: str = "#F1EEFA",
    accent_text: str = "#4D3885",
    emoji: str = "✨",
    refresh_images: bool = False,
    dry_run: bool = False,
) -> int:
    """Discover and append newly released POP MART blind-box series from Art Toy Familia."""
    path = PUBLIC_DATA_DIR / json_name
    prices_path = PUBLIC_DATA_DIR / "prices.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    prices: dict[str, float] = json.loads(prices_path.read_text(encoding="utf-8")) if prices_path.is_file() else {}

    existing_token_sets = [series_tokens(c.get("shortName") or c["name"]) for c in data["collections"]]
    used_ids = {it["id"] for it in data["items"]}
    tasks: list[tuple[str, str]] = []

    prods = fetch_shopify_products(f"https://arttoyfamilia.com/collections/{shelf_slug}/products.json?limit=250&page=1")
    added = 0
    for p in prods:
        t = (p.get("title") or "").strip()
        tl = t.lower()
        if any(bad in tl for bad in SKIP_POPMART_TITLE_WORDS):
            continue
        if shelf_slug not in tl or ("series" not in tl and "blind box" not in tl):
            continue
        vars_ok = extract_atf_variants(p)
        if len(vars_ok) < 4:
            continue

        short = re.sub(rf"^{re.escape(shelf_label)}\s+", "", t, flags=re.I)
        short = re.sub(r"\s*Blind\s*Box\s*$", "", short, flags=re.I).strip()
        if is_existing_series(short, existing_token_sets):
            continue
        existing_token_sets.append(series_tokens(short))

        cid = f"{id_prefix}-{slugify(short)}"
        rel_date = (p.get("created_at") or "")[:10]
        data["collections"].insert(0, {
            "id": cid,
            "name": f"{shelf_label} · {short}",
            "shortName": short,
            "subtitle": f"Blind Box Series ({len(vars_ok)} figures)",
            **({"releaseDate": rel_date} if rel_date else {}),
            "maker": "POP MART",
            "accent": accent,
            "accentSoft": accent_soft,
            "accentText": accent_text,
            "emoji": emoji,
        })
        handle = p.get("handle", "")
        prod_url = f"https://arttoyfamilia.com/products/{handle}" if handle else f"https://arttoyfamilia.com/collections/{shelf_slug}"
        for vt, img, price in vars_ok:
            iid = f"{cid}-{slugify(vt)}"
            if iid in used_ids:
                continue
            used_ids.add(iid)
            tasks.append((iid, img))
            if price is not None:
                prices[iid] = price
            data["items"].append({
                "id": iid,
                "collectionId": cid,
                "name": vt,
                "series": short,
                "rarity": "Secret" if "secret" in vt.lower() else "Regular",
                "image": f"/images/{iid}.webp",
                "sourceUrl": prod_url,
                "imageSourceUrl": img,
                **({"priceSourceUrl": prod_url} if price is not None else {}),
            })
            added += 1

    # Secondary discovery source: Toysez (catches newly released series before Art Toy Familia)
    existing_col_fig_names: list[set[str]] = []
    for c in data["collections"]:
        cid_c = c["id"]
        fnames = {
            slugify(re.sub(r"\s*\([^)]*\)", "", it["name"]))
            for it in data["items"]
            if it["collectionId"] == cid_c
        }
        if fnames:
            existing_col_fig_names.append(fnames)

    toysez_prods: list[dict] = []
    for pg in range(1, 4):
        batch = fetch_shopify_products(f"https://toysez.com/collections/{shelf_slug}/products.json?limit=250&page={pg}")
        if not batch:
            break
        toysez_prods.extend(batch)
        if len(batch) < 250:
            break

    tz_groups: dict[str, list[dict]] = {}
    for p in toysez_prods:
        t = (p.get("title") or "").strip()
        tl = t.lower()
        if any(bad in tl for bad in SKIP_POPMART_TITLE_WORDS) or any(bad in tl for bad in SKIP_VARIANT_WORDS):
            continue
        if "pop mart" in tl or "ring box" in tl:
            continue
        m = re.match(
            rf"^{re.escape(shelf_label)}\s+(.+?Series(?:\s+Blocks\s+Series)?)\s*[:\-–]?\s+(.+?)(?:\s*\((?:Confirmed Style|Secret Edition|1/\d+)\))?$",
            t,
            flags=re.I,
        )
        if not m:
            continue
        ser = re.sub(r"\s+", " ", m.group(1)).strip()
        fig = re.sub(r"\s+", " ", m.group(2)).strip()
        imgs = p.get("images") or []
        if not fig or not imgs or not imgs[0].get("src"):
            continue
        price = None
        if p.get("variants") and p["variants"][0].get("price"):
            try:
                pv = float(p["variants"][0]["price"])
                if pv > 0:
                    price = round(pv, 2)
            except Exception:
                pass
        handle = p.get("handle", "")
        tz_groups.setdefault(ser, []).append({
            "name": fig,
            "img": imgs[0]["src"],
            "price": price,
            "url": f"https://toysez.com/products/{handle}" if handle else f"https://toysez.com/collections/{shelf_slug}",
            "created_at": (p.get("created_at") or "")[:10],
            "secret": "secret" in tl or "1/144" in tl or "1/72" in tl,
        })

    for short, figs in tz_groups.items():
        if len(figs) < 4 or is_existing_series(short, existing_token_sets):
            continue
        cand_fnames = {slugify(re.sub(r"\s*\([^)]*\)", "", f["name"])) for f in figs}
        if any(
            len(cand_fnames & ef) / min(len(cand_fnames), len(ef)) >= 0.40
            for ef in existing_col_fig_names
            if ef
        ):
            continue
        existing_token_sets.append(series_tokens(short))
        existing_col_fig_names.append(cand_fnames)

        cid = f"{id_prefix}-{slugify(short)}"
        rel_date = figs[0].get("created_at") or ""
        data["collections"].insert(0, {
            "id": cid,
            "name": f"{shelf_label} · {short}",
            "shortName": short,
            "subtitle": f"Blind Box Series ({len(figs)} figures)",
            **({"releaseDate": rel_date} if rel_date else {}),
            "maker": "POP MART",
            "accent": accent,
            "accentSoft": accent_soft,
            "accentText": accent_text,
            "emoji": emoji,
        })
        for f in figs:
            iid = f"{cid}-{slugify(f['name'])}"
            if iid in used_ids:
                continue
            used_ids.add(iid)
            tasks.append((iid, f["img"]))
            if f["price"] is not None:
                prices[iid] = f["price"]
            data["items"].append({
                "id": iid,
                "collectionId": cid,
                "name": f["name"],
                "series": short,
                "rarity": "Secret" if f["secret"] else "Regular",
                "image": f"/images/{iid}.webp",
                "sourceUrl": f["url"],
                "imageSourceUrl": f["img"],
                **({"priceSourceUrl": f["url"]} if f["price"] is not None else {}),
            })
            added += 1

    # Repair any missing local WebPs from imageSourceUrl
    repaired = 0
    for it in data["items"]:
        img_rel = it.get("image", "")
        src = it.get("imageSourceUrl", "")
        if img_rel.startswith("/images/") and img_rel.endswith(".webp") and src.startswith("http"):
            img_path = PROJECT_ROOT / "public" / img_rel.lstrip("/")
            if not img_path.is_file() or refresh_images:
                tasks.append((it["id"], src))
                repaired += 1

    if tasks and not dry_run:
        print(f"Downloading {len(tasks)} {shelf_label} photos...")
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

    if added and not dry_run:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        if prices_path.is_file():
            prices_path.write_text(json.dumps(prices, indent=2) + "\n", encoding="utf-8")

    print(
        f"Summary ({shelf_label}): {len(data['collections'])} series, {len(data['items'])} figures "
        f"(discovered=+{added}, repaired_imgs={repaired})"
    )
    return added


# ---------------------------------------------------------------------------
# Shared live & baseline pricing helpers (used by all collectible fetchers)
# ---------------------------------------------------------------------------

PRICE_STOP = {
    "sonny", "angel", "smiski", "series", "blind", "box", "bag", "mini", "figure", "edition",
    "confirmed", "style", "limited", "the", "of", "in", "and", "with", "plush",
    "toy", "by", "jellycat", "pop", "mart", "sylvanian", "families", "calico", "critters",
    "secret", "hidden", "super", "opened", "glow", "dark",
}

CITY_EXCLUSIVE_PRICES: dict[str, float] = {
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


def price_toks(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - PRICE_STOP


def _make_price_entry(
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
        "toks": price_toks(label),
        "price": round(price, 2),
        "url": url,
        "image": image,
        "created_at": created_at,
        "is_secret": is_secret,
        "is_robby": is_robby,
        "is_lucky": is_lucky,
    }


def extract_price_entries(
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
                    entries.append(_make_price_entry(title, price, prod_url, fallback_img, created_at))
            except Exception:
                pass
        else:
            for v in variants:
                vt = v.get("title", "")
                vtl = vt.lower()
                if vtl == "default title" or any(
                    skip in vtl
                    for skip in ("full set", "fullset", "whole set", "confirmed figures", "sealed", "blind box", "single box")
                ):
                    continue
                try:
                    price = round(float(v.get("price", 0)) * fx, 2)
                    if 2.0 <= price <= 5000.0:
                        vid = v.get("id")
                        var_url = f"{prod_url}?variant={vid}" if (prod_url and vid) else prod_url
                        vimg = (v.get("featured_image") or {}).get("src") or img_by_id.get(v.get("image_id")) or fallback_img
                        entries.append(_make_price_entry(f"{title} {vt}", price, var_url, vimg, created_at))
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
    return extract_price_entries(products, fx=fx, store_origin=store_origin)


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
    return extract_price_entries(products, store_origin="https://arttoyfamilia.com")


def baseline_price(col_id: str, name: str, series: str, rarity: str) -> float:
    nl = name.lower()
    sl = series.lower()

    if col_id.startswith("smiski-"):
        if rarity == "Secret":
            return 85.0
        if "hippers" in col_id:
            return 16.5
        if col_id.startswith("smiski-acc-"):
            return 14.0
        return 13.5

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
        return 19.99

    if col_id.startswith("zs-"):
        if rarity == "Secret":
            return 130.0
        if col_id == "zs-standalone":
            return 45.0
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


def match_live_price(
    pool: list[dict], name: str, series: str, rarity: str
) -> tuple[float, str | None, str | None] | None:
    is_robby = "robby" in name.lower()
    is_secret = rarity == "Secret"
    is_lucky = rarity == "Lucky"

    nt = price_toks(name)
    st = price_toks(series)
    if not nt and not st:
        return None

    best_score = 0.0
    best_price: float | None = None
    best_url: str | None = None
    best_image: str | None = None

    for entry in pool:
        if is_robby != entry["is_robby"] or is_secret != entry["is_secret"] or is_lucky != entry["is_lucky"]:
            continue
        ptoks = entry["toks"]
        n_hit = len(nt & ptoks)
        s_hit = len(st & ptoks)
        n_ratio = (n_hit / len(nt)) if nt else 0.0
        s_ratio = (s_hit / len(st)) if st else 0.0

        if is_secret:
            if s_hit == 0 or s_ratio < 0.5:
                continue
            score = s_ratio * 12.0 + s_hit * 2.5 + n_ratio * 8.0 + n_hit * 2.0
            if is_robby and "unrefined" not in series.lower() and not any(
                y in series for y in ("2011", "2012", "2013", "2014", "2015", "2016", "2017", "2018")
            ):
                if ptoks & {"white", "purple", "blackish", "brown"}:
                    score -= 6.0
                if "2019" in ptoks:
                    score += 1.5
        else:
            if n_hit == 0 or n_ratio < 0.6:
                continue
            score = n_ratio * 10.0 + n_hit * 2.0 + s_ratio * 6.0 + s_hit

        if score > best_score:
            best_score = score
            best_price = entry["price"]
            best_url = entry.get("url")
            best_image = entry.get("image")

    if best_price is not None and best_score >= (13.0 if is_secret else 13.5):
        return (best_price, best_url, best_image)
    return None


def refresh_shelf_prices(
    json_name: str,
    pool: list[dict],
    fill_popmart_dates: bool = False,
    dry_run: bool = False,
) -> tuple[int, int]:
    """Match live/baseline prices for one shelf and merge into prices.json & prices-estimated.json."""
    path = PUBLIC_DATA_DIR / json_name
    prices_path = PUBLIC_DATA_DIR / "prices.json"
    est_path = PUBLIC_DATA_DIR / "prices-estimated.json"

    data = json.loads(path.read_text(encoding="utf-8"))
    prices: dict[str, float] = json.loads(prices_path.read_text(encoding="utf-8")) if prices_path.is_file() else {}
    est_set: set[str] = set(json.loads(est_path.read_text(encoding="utf-8"))) if est_path.is_file() else set()

    f_live = 0
    f_base = 0
    f_url_updated = 0

    for it in data.get("items") or []:
        iid = it["id"]
        col_id = it["collectionId"]
        name = it["name"]
        series = it["series"]
        rarity = it["rarity"]

        if iid in CITY_EXCLUSIVE_PRICES:
            prices[iid] = CITY_EXCLUSIVE_PRICES[iid]
            est_set.discard(iid)
            f_live += 1
            continue

        matched = match_live_price(pool, name, series, rarity)
        if matched is not None:
            matched_price, matched_url, matched_img = matched
            prices[iid] = matched_price
            est_set.discard(iid)
            if matched_url and it.get("priceSourceUrl") != matched_url:
                it["priceSourceUrl"] = matched_url
                f_url_updated += 1
            if matched_url and not it.get("sourceUrl"):
                it["sourceUrl"] = matched_url.split("?")[0]
                f_url_updated += 1
            if matched_img and not it.get("imageSourceUrl"):
                it["imageSourceUrl"] = matched_img
                f_url_updated += 1
            f_live += 1
        else:
            prices[iid] = baseline_price(col_id, name, series, rarity)
            est_set.add(iid)
            f_base += 1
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
                elif col_id.startswith("smiski-"):
                    it["sourceUrl"] = "https://smiski.com/e/products/"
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
                elif col_id.startswith("smiski-"):
                    it["priceSourceUrl"] = "https://ri-son.com/collections/smiki-blind-box"
                if it.get("priceSourceUrl"):
                    f_url_updated += 1

    if fill_popmart_dates:
        for c in data.get("collections") or []:
            if c.get("releaseDate") or c["id"].endswith(("mixed-sets", "standalone", "mixed")):
                continue
            ctoks = price_toks(c.get("shortName") or c["name"])
            best_dt = ""
            best_sc = 0.0
            if ctoks:
                for entry in pool:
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

    if not dry_run:
        if f_url_updated:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        prices_path.write_text(json.dumps(prices, indent=2) + "\n", encoding="utf-8")
        est_path.write_text(json.dumps(sorted(est_set), indent=2) + "\n", encoding="utf-8")

    print(
        f"  Prices ({json_name}): {f_live:4d} live | {f_base:4d} estimated | "
        f"{f_url_updated:4d} metadata/URL updates (pool={len(pool)})"
    )
    return f_live, f_base
