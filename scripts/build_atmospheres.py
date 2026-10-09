"""Builds the list of photos for the panel's background (`frontend/public/atmosferas.json`) from Unsplash.

    python scripts/build_atmospheres.py [how many to keep, default 200]

The key (Unsplash "Access Key") is read from `.secrets/unsplash_key.txt`, which git ignores; it is never printed or written anywhere else. The
demo tier allows 50 API requests an hour: this makes about 40 (the thumbnails come from the image CDN and do not count).

What it keeps: landscape photos, dark enough for white text (mean luminance of the thumbnail below `MAX_LUMINANCE`), without people or signs in
their description. The list stores links, not files (a thousand photos would weigh ~300 MB): the panel loads them from Unsplash's CDN, as their
terms ask, and shows the photographer's credit. Run it again whenever the list should be renewed; the result is deterministic for the same
search results.
"""
import io
import json
import os
import re
import sys
import time

import requests
from PIL import Image

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
KEY_FILE = os.path.join(ROOT, ".secrets", "unsplash_key.txt")
OUT = os.path.join(ROOT, "frontend", "public", "atmosferas.json")

# Travel-flavoured searches, with some of Mexico (the franchises' public).
QUERIES = [
    "sunset ocean waves", "misty forest", "mountain sunrise fog", "tropical beach dusk", "desert dunes golden hour",
    "lake reflection mountains", "starry night landscape", "coast cliffs sea", "canyon landscape", "waterfall jungle",
    "snow mountains dawn", "rainforest mist", "cenote mexico", "oaxaca landscape", "tulum beach sunrise",
    "volcano landscape", "island aerial sea", "autumn forest fog",
]
PAGES = 2
MAX_LUMINANCE = 0.46          # 0 = black, 1 = white: the heuristic that stands in for "white text will be readable"; measured on the thumbnail
MIN_WIDTH = 3000
PEOPLE_OR_SIGNS = re.compile(r"\b(man|men|woman|women|person|people|girl|boy|couple|child|kid|crowd|hiker|tourist|sign|text|billboard|logo|flag)\b", re.I)


def main() -> int:
    keep = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    key = open(KEY_FILE, encoding="utf-8-sig").read().strip()
    headers = {"Authorization": f"Client-ID {key}", "Accept-Version": "v1"}
    seen, candidates = set(), []
    for query in QUERIES:
        for page in range(1, PAGES + 1):
            r = requests.get("https://api.unsplash.com/search/photos", headers=headers, timeout=30,
                             params={"query": query, "orientation": "landscape", "per_page": 30, "page": page, "content_filter": "high"})
            if r.status_code != 200:
                print(f"stop: the API answered {r.status_code} for {query!r} page {page}")
                if r.status_code in (401, 403, 429):
                    break
                continue
            for item in r.json().get("results", []):
                if item["id"] in seen or item.get("width", 0) < MIN_WIDTH:
                    continue
                seen.add(item["id"])
                candidates.append(item)
            time.sleep(0.3)
    print("candidates:", len(candidates))

    photos = []
    for item in candidates:
        description = " ".join(filter(None, [item.get("alt_description"), item.get("description")]))
        if PEOPLE_OR_SIGNS.search(description):
            continue
        thumb = requests.get(item["urls"]["small"], timeout=30)
        if thumb.status_code != 200:
            continue
        gray = Image.open(io.BytesIO(thumb.content)).convert("L")
        pixels = list(gray.getdata())
        luminance = sum(pixels) / len(pixels) / 255
        if luminance > MAX_LUMINANCE:
            continue
        raw = item["urls"]["raw"].split("&w=")[0].split("?w=")[0]   # keeps the `ixid` Unsplash asks to keep; the size is added by the panel
        photos.append({"i": item["id"], "u": raw, "a": item["user"]["name"], "l": item["user"]["links"]["html"], "c": item.get("color") or "#1f2937", "b": round(luminance, 2)})
    photos.sort(key=lambda p: p["b"])     # the darkest first, so a short list keeps the most readable ones
    photos = photos[:keep]
    photos.sort(key=lambda p: p["i"])     # a stable order for the file
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(photos, f, ensure_ascii=False, separators=(",", ":"))
    print(f"kept {len(photos)} photos -> {os.path.relpath(OUT, ROOT)} ({os.path.getsize(OUT) // 1024} KB)")
    return 0 if photos else 1


if __name__ == "__main__":
    raise SystemExit(main())
