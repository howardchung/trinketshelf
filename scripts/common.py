"""Shared helpers for TrinketShelf catalog data-fetching scripts."""

from __future__ import annotations

import json
import os
import re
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


def scrape_sonnyangel_tabs(url: str) -> dict[str, list[tuple[str, str]]]:
    """Parse FooGallery tab sections from an official sonnyangel.com products page."""
    html = fetch_text(url)
    body = html[html.find("<body") :]
    parts = re.split(r'(<h2[^>]*class="tabtitle"[^>]*>.*?</h2>)', body, flags=re.S | re.I)

    result: dict[str, list[tuple[str, str]]] = {}
    current_tab: str | None = None
    for part in parts:
        hm = re.match(r'<h2[^>]*class="tabtitle"[^>]*>(.*?)</h2>', part, re.S | re.I)
        if hm:
            current_tab = unescape(re.sub(r"<[^>]+>", "", hm.group(1))).strip()
            result[current_tab] = []
            continue
        if current_tab is None:
            continue
        for m in re.finditer(
            r'<a[^>]+href="(https://www\.sonnyangel\.com/[^"]+\.(?:jpg|jpeg|png|webp))"[^>]*>',
            part,
            re.I,
        ):
            tag = m.group(0)
            img_url = m.group(1)
            tm = re.search(r'data-caption-title="([^"]+)"|title="([^"]+)"', tag)
            name = unescape((tm.group(1) or tm.group(2)).strip()) if tm else ""
            if img_url not in [u for _, u in result[current_tab]]:
                result[current_tab].append((name, img_url))
    return result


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
        "sonny", "angel", "skullpanda", "zsiga", "tinytiny", "series", "edition",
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
