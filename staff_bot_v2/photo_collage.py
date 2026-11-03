# -*- coding: utf-8 -*-
"""The photos of an option as ONE picture (Edgar, 2026-11-03: «5 imágenes por opción, cada una con 4 fotos» instead of up to five loose photos per option, which filled the phone's gallery).

A photo is kept in a result as a REFERENCE (`ref`): either the id of one of HotelDO's own pictures (a UUID, as it always was) or an address on one of the few public CDNs of the portals, checked here against a pattern and
rewritten to the size the collage needs. Nothing else is ever stored or fetched, so a result that came from a browser cannot make the server fetch an arbitrary address (the stored result is read back by the picture's route).
What each portal gives (read live from the worker on 2026-11-03, all fetched WITHOUT a session):
- HotelDO: `media.staticontent.com/media/pictures/<uuid>/1200x800` (the card's own pictures).
- Xiinbal: the hotel's gallery on its page (`.dev-gallery-hotel-image`), behind `cdn.travelconline.com/images/fit-in/<w>x0/filters:…/<origin>`, an image resizer in front of the hotel-data provider's storage.
- Travel Inn: the card carries ONE picture (`img.cdnpth.com/media/<hotel>/<uuid>_main.jpg`) and the hotel's page the photos of its ROOMS (`img.cdnpth.com/media/<signature>/720x480/…`): its collage is the main
  photo plus room photos, not a gallery of the hotel (there is no gallery in the DOM before it is opened).
`compose` is the only place that fetches: https only, no redirects, a size cap, a time cap, and the pattern above. A photo that cannot be read is skipped; no photo readable is None (the route answers 404)."""
from __future__ import annotations

import io
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote

HOTELDO_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
HOTELDO_URL = "https://media.staticontent.com/media/pictures/{id}/1200x800"
_TRAVELINN = re.compile(r"https://img\.cdnpth\.com/media/[A-Za-z0-9_\-=/.]{1,160}(\?tx=[A-Za-z0-9_,]{1,60})?")
_XIINBAL = re.compile(r"https://cdn\.travelconline\.com/images/fit-in/(\d{2,4})x0/filters:quality\(75\):strip_metadata\(\):format\(webp\)/(https%3A%2F%2F[A-Za-z0-9.%_\-]{1,200})")
_XIINBAL_ORIGINS = ("static-images.webbeds.com", "photos.hotelbeds.com", "tr2storage.blob.core.windows.net")
TILE_WIDTH = 900              # the size asked of the portals' resizers: a tile of the collage is at most 600 px wide, 900 leaves room to crop
MAX_BYTES = 6 * 1024 * 1024   # one photo
FETCH_SECONDS = (4, 10)       # connect, read
MAX_REFS = 5                  # kept per option; the collage uses the first four
SIZE = (1200, 800)


def normalize(ref: object) -> str | None:
    """The reference to keep for a photo, or None when it is not one of the shapes above. A portal's address is rewritten to `TILE_WIDTH` wide; a UUID stays as it is."""
    if not isinstance(ref, str) or not ref or len(ref) > 400:
        return None
    if HOTELDO_ID.fullmatch(ref):
        return ref
    match = _XIINBAL.fullmatch(ref)
    if match:
        origin = unquote(match.group(2)).split("://", 1)[1].split("/", 1)[0]
        return f"https://cdn.travelconline.com/images/fit-in/{TILE_WIDTH}x0/filters:quality(75):strip_metadata():format(webp)/{match.group(2)}" if origin in _XIINBAL_ORIGINS else None
    if _TRAVELINN.fullmatch(ref):
        if ref.endswith("_main.jpg") or "_main.jpg?" in ref:   # the card's picture: asked at the collage's size (the card's own is 255 px wide)
            return ref.split("?", 1)[0] + "?tx=g_auto,w_900,h_600,c_fill"
        return ref
    return None


def url_of(ref: str) -> str:
    return HOTELDO_URL.format(id=ref) if HOTELDO_ID.fullmatch(ref) else ref


def clean(refs: object, limit: int = MAX_REFS) -> list[str]:
    """The valid, distinct references of a list, in order."""
    out: list[str] = []
    for ref in refs if isinstance(refs, list) else []:
        kept = normalize(ref)
        if kept and kept not in out:
            out.append(kept)
        if len(out) >= limit:
            break
    return out


def _fetch(ref: str, get) -> bytes | None:
    try:
        response = get(url_of(ref), timeout=FETCH_SECONDS, allow_redirects=False, stream=True)
        if response.status_code != 200 or not (response.headers.get("content-type") or "").lower().startswith("image/"):
            return None
        data = response.raw.read(MAX_BYTES + 1, decode_content=True) if hasattr(response, "raw") and response.raw is not None else response.content
        return data if 0 < len(data) <= MAX_BYTES else None
    except Exception:   # noqa: BLE001  a photo that cannot be read is skipped
        return None


def _layout(count: int) -> list[tuple[int, int, int, int]]:
    """(x, y, w, h) of each photo on a canvas of `SIZE`: 1 = the whole, 2 = side by side, 3 = one tall + two stacked, 4 = 2 × 2. A 6 px gutter is left by the caller."""
    w, h = SIZE
    if count == 1:
        return [(0, 0, w, h)]
    if count == 2:
        return [(0, 0, w // 2, h), (w // 2, 0, w // 2, h)]
    if count == 3:
        return [(0, 0, w // 2, h), (w // 2, 0, w // 2, h // 2), (w // 2, h // 2, w // 2, h // 2)]
    return [(0, 0, w // 2, h // 2), (w // 2, 0, w // 2, h // 2), (0, h // 2, w // 2, h // 2), (w // 2, h // 2, w // 2, h // 2)]


def compose(refs: list[str], *, get=None, how_many: int = 4) -> bytes | None:
    """The JPEG of the first `how_many` photos that can be read, in a grid; None when none can. `get` is `requests.get` (a test gives its own)."""
    from PIL import Image, ImageOps
    if get is None:
        import requests
        get = requests.get
    wanted = clean(list(refs), how_many + 2)   # two spare: a photo that fails is replaced by the next
    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(lambda ref: _fetch(ref, get), wanted))
    images = []
    for data in fetched:
        if data is None:
            continue
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
            images.append(ImageOps.exif_transpose(image).convert("RGB"))
        except Exception:   # noqa: BLE001
            continue
        if len(images) == how_many:
            break
    if not images:
        return None
    canvas = Image.new("RGB", SIZE, (255, 255, 255))
    gutter = 3
    for image, (x, y, w, h) in zip(images, _layout(len(images))):
        tile = ImageOps.fit(image, (w - 2 * gutter, h - 2 * gutter), Image.LANCZOS)
        canvas.paste(tile, (x + gutter, y + gutter))
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=82, optimize=True)
    return out.getvalue()


# ----------------------------------------------------------------------------- the signed address of a collage

PHOTO_SALT = "staff-bot-v2-photo-collage"
VALID_SECONDS = 7 * 3600   # a little more than the six hours an option stays current


def _serializer():
    from itsdangerous import URLSafeTimedSerializer
    from staff_bot_v2 import download_links
    return URLSafeTimedSerializer(download_links.get_secret(), salt=PHOTO_SALT)


def photo_url(base_url: str, tenant_id: int, job_id: int, number: int) -> str:
    """The address of the collage of option `number` of the search `job_id`. The token says which search of which franchise; the photos are read back from the stored result, never from the address."""
    return f"{base_url.rstrip('/')}/foto/{_serializer().dumps({'t': tenant_id, 'j': job_id, 'n': number})}.jpg"


def read_photo_token(token: str) -> tuple[int, int, int] | None:
    """`(tenant_id, job_id, number)` of a valid, unexpired token, else None."""
    from itsdangerous import BadData
    try:
        data = _serializer().loads(token, max_age=VALID_SECONDS)
        return int(data["t"]), int(data["j"]), int(data["n"])
    except (BadData, KeyError, TypeError, ValueError):
        return None
