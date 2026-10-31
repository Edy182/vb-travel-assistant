# -*- coding: utf-8 -*-
"""The page that takes the one-tap search link to the browser that has the extension (document 55, Edgar 2026-10-29): Firefox on Android, Orion on iPhone.

The link the bot sends used to be the agency's HotelDO address with the job in its fragment: tapped in WhatsApp it opened in the phone's DEFAULT browser (Chrome), not in Firefox where the extension and the
session are. Now the link points to this page, `/abrir/<agency's HotelDO host>#v=<the same payload>`:
- on a desktop, or already inside Firefox, it goes straight to the HotelDO address (the page is a hop that nobody sees);
- on Android in another browser it shows ONE big button that opens the address in Firefox through an `intent://` link, and also tries it once by itself. Chrome only launches another app after a tap, so the button is
  the part that works; the automatic try is a bonus where the browser allows it (document 55 says what was and was not verified);
- whatever happens, «Copiar enlace» and a plain link are there, so nobody is stuck.

The payload (the job, the single-use token, where to post) travels in the FRAGMENT, which no browser sends to a server: this page's server never sees it, and neither does HotelDO's. The page only validates its shape.
The host is validated here (an agency's own `*.e-agencias.com`) and written into the page as JSON, never as markup.
"""
from __future__ import annotations

import json
import re

HOTELDO_HOST = re.compile(r"^[a-z0-9][a-z0-9-]*\.e-agencias\.com$")
FIREFOX_PACKAGE = "org.mozilla.firefox"   # the release app; Beta and Nightly have other package names and are not covered

HEADERS = {   # the page is static and needs only its own inline script and style
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
}

_PAGE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer"><meta name="robots" content="noindex">
<title>Abrir tu búsqueda</title>
<style>
body{font-family:system-ui,sans-serif;margin:0;padding:24px 16px;background:#f6f4ef;color:#1d1d1b}
main{max-width:420px;margin:0 auto}
h1{font-size:1.35rem;margin:0 0 12px}
p{line-height:1.45;margin:0 0 16px}
.button{display:block;box-sizing:border-box;width:100%;padding:16px;margin:0 0 12px;border:0;border-radius:12px;font-size:1.05rem;text-align:center;text-decoration:none;cursor:pointer;background:#e66000;color:#fff}
.quiet{background:#fff;color:#1d1d1b;border:1px solid #cfcac0}
.small{font-size:.85rem;color:#5b5a55}
[hidden]{display:none!important}
</style></head>
<body><main>
<h1>Abrir tu búsqueda</h1>
<p id="msg">Un momento…</p>
<a id="go" class="button" hidden>Abrir en Firefox</a>
<button id="copy" class="button quiet" type="button" hidden>Copiar enlace</button>
<a id="plain" class="button quiet" hidden>Abrir en este navegador</a>
<p class="small">Necesitas el navegador con la extensión de Voyage (Firefox en Android, Orion en iPhone) y tu sesión de HotelDO iniciada.</p>
</main>
<script>
(function () {
  var host = __HOST__;
  var el = function (id) { return document.getElementById(id); };
  var payload = __PAYLOAD__;   // a short link hands the payload over here; a long one carries it in the fragment
  var found = payload ? [null, payload] : /^#v=([A-Za-z0-9_-]{20,6000})$/.exec(location.hash);
  if (!found) { el("msg").textContent = "Este enlace está incompleto. Pídele a Voyage que te mande otro."; return; }
  var plain = "https://" + host + "/#v=" + found[1];
  var ua = navigator.userAgent || "";
  var android = /Android/i.test(ua);
  var ios = /iPhone|iPad|iPod/i.test(ua) || (/Macintosh/i.test(ua) && navigator.maxTouchPoints > 1);   // an iPad asks for the desktop site and says Macintosh
  if ((!android && !ios) || (android && /Firefox\\//i.test(ua))) { location.replace(plain); return; }   // a computer, or Firefox on Android: nothing to choose
  // Android: Firefox, through an intent link. iPhone and iPad: Orion (the only iOS browser found that takes WebExtensions), through its own address scheme. A browser cannot tell from here whether it already IS Orion, so on
  // iOS the page always shows its buttons: inside Orion «Abrir en este navegador» is the way on.
  var target = android ? "intent://" + host + "/#v=" + found[1] + "#Intent;scheme=https;package=__PACKAGE__;end" : "orion://open-url?url=" + encodeURIComponent(plain);
  var app = android ? "Firefox" : "Orion";
  el("go").href = target;
  el("go").textContent = "Abrir en " + app;
  el("plain").href = plain;
  el("msg").textContent = "Toca el botón para abrirla en " + app + ", donde tienes la extensión y tu sesión de HotelDO.";
  ["go", "copy", "plain"].forEach(function (id) { el(id).hidden = false; });
  el("copy").addEventListener("click", function () {
    var done = function () { el("copy").textContent = "Enlace copiado: pégalo en " + app; };
    if (navigator.clipboard && navigator.clipboard.writeText) { navigator.clipboard.writeText(plain).then(done, function () { window.prompt("Copia este enlace", plain); }); }
    else { window.prompt("Copia este enlace", plain); }
  });
  setTimeout(function () { location.href = target; }, 400);   // Chrome on Android only follows an intent after a tap; where the browser allows it, this saves the tap
})();
</script></body></html>
"""


def valid_host(host: str) -> bool:
    return bool(HOTELDO_HOST.match(host or ""))


PAYLOAD = re.compile(r"^[A-Za-z0-9_-]{20,6000}$")


def page(host: str, payload: str | None = None) -> str | None:
    """The page for an agency's HotelDO host, or None when the host (or the payload) is not valid (nothing is written into the page that was not validated). With `payload` (a short link) it is
    written into the page as JSON; without it the page reads the fragment as before."""
    if not valid_host(host) or (payload is not None and not PAYLOAD.match(payload)):
        return None
    return _PAGE.replace("__HOST__", json.dumps(host)).replace("__PAYLOAD__", json.dumps(payload)).replace("__PACKAGE__", FIREFOX_PACKAGE)


GONE_PAGE = """<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Enlace vencido</title></head>
<body style="font-family:system-ui,sans-serif;padding:24px 16px;background:#f6f4ef;color:#1d1d1b"><main style="max-width:420px;margin:0 auto"><h1 style="font-size:1.35rem">Este enlace ya no sirve</h1>
<p>Venció o ya se usó. Pídele a Voyage que te mande otro.</p></main></body></html>"""
