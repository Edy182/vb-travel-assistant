"""The files an installed Firefox asks for to update the Voyage extension by itself (document 55): the update manifest `updates.json` and the signed `.xpi` of each version.

They are written by `browser_assistant/sign_firefox.py` into `staff_bot_v2/extension_signed/` and committed with the code, so a deploy publishes them. They live under `staff_bot_v2/` on purpose: Railway builds `staff-bot-web` only when a watched folder changes and a release that touched only `browser_assistant/` was SKIPPED (2026-10-28), so a new signature must change a path it always watches. The manifest's `update_url` points at
`/extension/updates.json`. The files are public on purpose (an update server has to be) and carry no secret: the extension's code is readable in any browser that runs it. Only those names are
ever served, so no other path of the project can be read through this door.
"""
import pathlib
import re

SIGNED_DIR = pathlib.Path(__file__).resolve().parent / "extension_signed"
XPI_NAME = re.compile(r"voyage-assistant-\d+\.\d+\.\d+\.xpi")
CHROME_ZIP = re.compile(r"voyage-assistant-\d+\.\d+\.\d+-chrome\.zip")   # the Chrome build (Manifest V3), unsigned: to try it in a browser that takes Chrome extensions from a file (Orion on iOS); the Chrome Web Store signs its own copy


def latest_xpi() -> str | None:
    """The file name of the newest signed Firefox version, or None when there is none."""
    found = [(tuple(int(n) for n in re.findall(r"\d+", path.name)), path.name) for path in SIGNED_DIR.glob("voyage-assistant-*.xpi") if XPI_NAME.fullmatch(path.name)]
    return max(found)[1] if found else None


def latest_version() -> tuple[tuple[int, int, int], str] | None:
    """`((major, minor, patch), file name)` of the newest signed Firefox version, or None."""
    name = latest_xpi()
    found = re.search(r"(\d+)\.(\d+)\.(\d+)\.xpi$", name or "")
    return (tuple(int(n) for n in found.groups()), name) if found else None


def read(name: str) -> tuple[bytes, str] | None:
    """`(content, mimetype)` of the update manifest or of a signed version, `None` for anything else or a file that is not there."""
    if name in ("updates.json", "config.json"):   # config.json: the selectors of the portal's structure that every installed copy follows (document 55)
        path, mime = SIGNED_DIR / name, "application/json"
    elif XPI_NAME.fullmatch(name):
        path, mime = SIGNED_DIR / name, "application/x-xpinstall"
    elif CHROME_ZIP.fullmatch(name):
        path, mime = SIGNED_DIR / name, "application/zip"
    else:
        return None
    return (path.read_bytes(), mime) if path.is_file() else None
