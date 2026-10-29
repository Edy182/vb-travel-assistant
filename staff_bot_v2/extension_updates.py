"""The files an installed Firefox asks for to update the Voyage extension by itself (document 55): the update manifest `updates.json` and the signed `.xpi` of each version.

They are written by `browser_assistant/sign_firefox.py` into `browser_assistant/signed/` and committed with the code, so a deploy publishes them. The manifest's `update_url` points at
`/extension/updates.json`. The files are public on purpose (an update server has to be) and carry no secret: the extension's code is readable in any browser that runs it. Only those names are
ever served, so no other path of the project can be read through this door.
"""
import pathlib
import re

SIGNED_DIR = pathlib.Path(__file__).resolve().parents[1] / "browser_assistant" / "signed"
XPI_NAME = re.compile(r"voyage-assistant-\d+\.\d+\.\d+\.xpi")


def read(name: str) -> tuple[bytes, str] | None:
    """`(content, mimetype)` of the update manifest or of a signed version, `None` for anything else or a file that is not there."""
    if name == "updates.json":
        path, mime = SIGNED_DIR / name, "application/json"
    elif XPI_NAME.fullmatch(name):
        path, mime = SIGNED_DIR / name, "application/x-xpinstall"
    else:
        return None
    return (path.read_bytes(), mime) if path.is_file() else None
