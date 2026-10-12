"""Builds the list of photos for the panel's background (`frontend/public/atmosferas.json`) from Unsplash.

    python scripts/build_atmospheres.py [how many to keep, default 200]

The key (Unsplash "Access Key") is read from `.secrets/unsplash_key.txt`, which git ignores; it is never printed or written anywhere else. The
demo tier allows 50 API requests an hour: this makes about 40 (the thumbnails come from the image CDN and do not count).

What it keeps: landscape photos of at least `MIN_WIDTH` pixels (so they stay sharp on a large screen), dark enough for white text (mean luminance of
the thumbnail below `MAX_LUMINANCE`), without people or signs in their description; of those, the most liked ones (a stand-in for quality).
The search results are cached in `.secrets/unsplash_candidates.json`, so changing a filter does not spend API requests. The list stores links, not files (a thousand photos would weigh ~300 MB): the panel loads them from Unsplash's CDN, as their
terms ask, and shows the photographer's credit. Run it again whenever the list should be renewed; the result is deterministic for the same
search results.
"""
import io
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from PIL import Image

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
KEY_FILE = os.path.join(ROOT, ".secrets", "unsplash_key.txt")
OUT = os.path.join(ROOT, "frontend", "public", "atmosferas.json")
CACHE = os.path.join(ROOT, ".secrets", "unsplash_candidates.json")

# Travel-flavoured searches, with some of Mexico (the franchises' public).
QUERIES = [
    "sunset ocean waves", "misty forest", "mountain sunrise fog", "tropical beach dusk", "desert dunes golden hour",
    "lake reflection mountains", "starry night landscape", "coast cliffs sea", "canyon landscape", "waterfall jungle",
    "snow mountains dawn", "rainforest mist", "cenote mexico", "oaxaca landscape", "tulum beach sunrise",
    "volcano landscape", "island aerial sea", "autumn forest fog",
]
PAGES = 2
MAX_LUMINANCE = 0.46          # 0 = black, 1 = white: the heuristic that stands in for "white text will be readable"; measured on the thumbnail
MIN_WIDTH = 4000
EXCLUDED = {
    "KBUGddbXXHs",
    "t7jnSSpS3no",
    "DDhET-updco",
    "ONdJJPStDJY",
    "e5sp18O40yA",
    "fu8cGhFH7R0",
    "efm0EirfOBQ",
    "htxSFh0Pxas",
    "iIqAm41Z-6s",
    "l7M7_tuqrZI",
    "uILhNE1VcwA",
    "pzlucLptJMs",
    "wF2JJU-A-to",
    "wedFZeU2JFU",
    "z88oEUH4Z1I",
    "-lM3L469FLk",
    "3B8WUlNGRkI",
    "3Lwdjy1YuxM",
    "4BjRH993RtE",
    "4FRwye7SAiI",
    "CTIwWCnTL2M",
    "FzURx0rFhUk",
    "HY6n735Cu8o",
    "PCuuOOTo14g",
    "QCrxbHR1TVg",
    "RtVpWYvjpOY",
    "iZKH93ndG0U",
    "jKZ2iUsaqXk",
}   # photos Edgar looked at and did not want (scripts/photo_gallery.py)
MIN_VIVID_SHARE = 0.12        # the hue of a photo counts only if at least this share of its pixels is colorful; fog and night come out without one
PEOPLE_OR_SIGNS = re.compile(r"\b(man|men|woman|women|person|people|girl|boy|couple|child|kid|crowd|hiker|tourist|sign|text|billboard|logo|flag)\b", re.I)


def dominant_hue(picture):
    """The hue (0-359) of the most colorful part of the photo, or None when it has none (fog, night, black and white). The panel derives its accent from it."""
    hsv = picture.convert("HSV").resize((64, 64))
    buckets = [0.0] * 36
    colorful = 0
    data = list(hsv.getdata())
    for h, s, v in data:
        if s > 80 and v > 70:      # 0-255 scales: saturated and not too dark
            buckets[int(h / 256 * 36) % 36] += s * v
            colorful += 1
    if colorful / len(data) < MIN_VIVID_SHARE:
        return None
    best = max(range(36), key=lambda i: buckets[i])
    return best * 10 + 5


def main() -> int:
    keep = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    key = open(KEY_FILE, encoding="utf-8-sig").read().strip()
    headers = {"Authorization": f"Client-ID {key}", "Accept-Version": "v1"}
    seen, candidates = set(), []
    if os.path.exists(CACHE):
        candidates = json.load(open(CACHE, encoding="utf-8"))
        QUERIES.clear()   # nothing to ask: the cache is the answer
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
                if item["id"] in seen:
                    continue
                seen.add(item["id"])
                candidates.append(item)
            time.sleep(0.3)
    if QUERIES and candidates:
        json.dump(candidates, open(CACHE, "w", encoding="utf-8"))
    candidates = [c for c in candidates if c.get("width", 0) >= MIN_WIDTH and c["id"] not in EXCLUDED]
    print("candidates:", len(candidates))

    def measure(item):
        description = " ".join(filter(None, [item.get("alt_description"), item.get("description")]))
        if PEOPLE_OR_SIGNS.search(description):
            return None
        try:
            thumb = requests.get(item["urls"]["small"], timeout=30)
        except requests.RequestException:
            return None
        if thumb.status_code != 200:
            return None
        picture = Image.open(io.BytesIO(thumb.content)).convert("RGB")
        pixels = list(picture.convert("L").getdata())
        luminance = sum(pixels) / len(pixels) / 255
        if luminance > MAX_LUMINANCE:
            return None
        hue = dominant_hue(picture)
        raw = item["urls"]["raw"].split("&w=")[0].split("?w=")[0]   # keeps the `ixid` Unsplash asks to keep; the size is added by the panel
        return {"i": item["id"], "u": raw, "a": item["user"]["name"], "l": item["user"]["links"]["html"], "c": item.get("color") or "#1f2937", "b": round(luminance, 2), "k": item.get("likes", 0), "h": hue}

    with ThreadPoolExecutor(max_workers=8) as pool:
        photos = [p for p in pool.map(measure, candidates) if p]
    print("dark enough and without people:", len(photos))
    photos.sort(key=lambda p: -p["k"])    # the most liked first: among the readable ones, the ones other people found best
    photos = photos[:keep]
    for p in photos:
        del p["k"]
    photos.sort(key=lambda p: p["i"])     # a stable order for the file
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(photos, f, ensure_ascii=False, separators=(",", ":"))
    print(f"kept {len(photos)} photos -> {os.path.relpath(OUT, ROOT)} ({os.path.getsize(OUT) // 1024} KB)")
    return 0 if photos else 1


if __name__ == "__main__":
    raise SystemExit(main())
