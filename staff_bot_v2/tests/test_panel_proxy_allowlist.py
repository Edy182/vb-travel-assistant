# -*- coding: utf-8 -*-
"""Every route the staff bot's server registers for the panel must be on the allowlist of the panel's proxy (`frontend/src/app/api/[...path]/route.ts`, `STAFF_BOT_PATHS`).

Why this exists (2026-10-22, Edgar: «cuando doy click ahí no pasa nada»): a route that is not on the list does not fail loudly: the proxy sends it to the OLD server, which answers 404, and the screen quietly shows nothing. It happened three times (the client's phone, the commission receipts, choosing an option), each found by a person, never by a test, because the screens were checked in a browser with the routes simulated BEFORE the proxy. This reads both sides from source and fails the moment a new route is registered without its line in the proxy."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROXY = ROOT / "frontend" / "src" / "app" / "api" / "[...path]" / "route.ts"
SERVER_MODULES = sorted((ROOT / "staff_bot_v2").glob("panel_*.py"))

# routes of the server that no screen calls (so they are not proxied on purpose); each one says why
NO_SCREEN = {
    "/api/crm/monitor/accesos": "read by the platform administrator with a token, not by a panel screen",
}


def proxied_patterns() -> list[re.Pattern]:
    block = PROXY.read_text(encoding="utf-8").split("const STAFF_BOT_PATHS = [")[1].split("];")[0]
    return [re.compile(m.group(1)) for m in re.finditer(r"^\s*/(\^.*?\$)/,", block, re.M)]


def panel_routes() -> set[tuple[str, str]]:
    found = set()
    for module in SERVER_MODULES:
        for m in re.finditer(r'@app\.(get|post|put|patch|delete)\(\s*"(/api/crm/[^"]+)"', module.read_text(encoding="utf-8")):
            found.add((m.group(1).upper(), re.sub(r"<[^>]+>", "1", m.group(2))))
    return found


def test_the_proxy_list_is_read_and_the_routes_are_found():
    assert len(proxied_patterns()) >= 9 and len(panel_routes()) >= 25   # a parse that finds nothing would pass the real test for the wrong reason


def test_every_panel_route_of_the_server_is_on_the_proxy_allowlist():
    patterns = proxied_patterns()
    missing = sorted(f"{method} {path}" for method, path in panel_routes() if path not in NO_SCREEN and not any(p.match(path) for p in patterns))
    assert not missing, f"not on STAFF_BOT_PATHS in the panel's proxy (they would go to the old server and answer 404): {missing}"
