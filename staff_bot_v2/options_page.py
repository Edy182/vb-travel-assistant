# -*- coding: utf-8 -*-
"""The page of ALL the options of a search (Edgar, 2026-11-03): «ver todos» used to send the HotelDO list as a WhatsApp text, which ignored Xiinbal and Travel Inn and cannot hold 40 hotels. Now the bot sends a link to a page with
one compact row per hotel of every platform, ordered by price, with filters, a checkbox per row, and ONE text for the client that is built as rows are ticked (without the commission).

What it deliberately does NOT do (Edgar: «no duplicar lo que el portal ya hace mejor»): rooms, a flight picker with recalculated prices, fares, payment. A row says which flight its price includes and has a button that opens
the platform for what the portal does better. In this first version that button opens the platform's home (HotelDO: the agency's own address), not the hotel's page: DECLARED, a deep link per hotel needs each portal's session.
The page shows the agent's COMMISSION, so its address is a signed token that expires (`PAGE_SALT`, 7 h): it must not be forwarded to a client (the text to copy has no commission). The page is rendered on the server from
the stored result and has no external resource except the hotels' photos (public, the same references `photo_collage` validates)."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from html import escape

from staff_bot_v2 import photo_collage, portal_format as fmt, portal_packages as pk, portal_quotes as pq

PAGE_SALT = "staff-bot-v2-options-page"
VALID_SECONDS = 7 * 3600
PLATFORM_HOME = {"Travel Inn": "https://res.priceagencies.com.mx/", "Xiinbal": "https://xiinbal.paquetedinamico.com/"}
THUMB_SIZE = "316x311"   # HotelDO's picture sizes are part of its path: the page asks the small one for the row's thumbnail


def _serializer():
    from itsdangerous import URLSafeTimedSerializer
    from staff_bot_v2 import download_links
    return URLSafeTimedSerializer(download_links.get_secret(), salt=PAGE_SALT)


def page_url(base_url: str, tenant_id: int, job_id: int) -> str:
    return f"{base_url.rstrip('/')}/opciones/{_serializer().dumps({'t': tenant_id, 'j': job_id})}"


def read_token(token: str) -> tuple[int, int] | None:
    from itsdangerous import BadData
    try:
        data = _serializer().loads(token, max_age=VALID_SECONDS)
        return int(data["t"]), int(data["j"])
    except (BadData, KeyError, TypeError, ValueError):
        return None


def latest_job(conn, tenant_id: int, person_id: int, now: datetime | None = None):
    """`(job_id, request, result)` of the person's latest fresh hotel or package search, or None."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT id, request, result FROM portal_quote_jobs WHERE tenant_id = %s AND vendedor_id = %s AND status = 'received' AND received_at > %s AND request->>'mode' = ANY(%s) "
                    "AND request->'faresFor' IS NULL ORDER BY received_at DESC, id DESC LIMIT 1", (tenant_id, person_id, now - pq.RESULT_FRESH, ["packages", "hotels"]))
        row = cur.fetchone()
    return row if row and row[2].get("ok") and row[2].get("hotels") else None


def job_for_page(conn, tenant_id: int, job_id: int, now: datetime | None = None):
    """`(request, result)` of a stored search of this franchise that is still fresh (the page of an old search says so instead of showing old prices), or None."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT request, result, received_at FROM portal_quote_jobs WHERE id = %s AND tenant_id = %s AND status = 'received' AND request->>'mode' = ANY(%s)", (job_id, tenant_id, ["packages", "hotels"]))
        row = cur.fetchone()
    if row is None or not row[2] or now - row[2] > pq.RESULT_FRESH or not row[1].get("ok") or not row[1].get("hotels"):
        return None
    return row[0], row[1]


def _thumb(ref: str) -> str:
    """The row's thumbnail: HotelDO's small size (its size is in the path); the other portals' addresses are already one size and are used as they are."""
    return photo_collage.HOTELDO_URL.format(id=ref).rsplit("/", 1)[0] + "/" + THUMB_SIZE if photo_collage.HOTELDO_ID.fullmatch(ref) else ref


def _flight_label(legs: list[dict]) -> str:
    return fmt.airlines_of(legs) + (f", {fmt.stops_summary(legs)}" if fmt.stops_summary(legs) else "")


def _flight_short(legs: list[dict], check_in: str, check_out: str) -> str:
    if not legs:
        return ""
    parts = [f"{'Ida' if i == 0 else 'Vuelta'} {fmt.day_label(check_in if i == 0 else check_out)} {fmt.clock(leg['depart'])} → {fmt.clock(leg['arrive'])}" for i, leg in enumerate(legs[:2])]
    return f"{_flight_label(legs)} · " + " · ".join(parts)


def _client_block(request: dict, hotel: dict, total: float, legs: list[dict], package: bool) -> list[str]:
    """The option as it goes to the client: the same compact block as the agent's message, with NO commission and `{n}` where its number goes."""
    money = pk._peso if package else (lambda amount: pq._money(amount, hotel["price_currency"]))   # noqa: E731  (a package is always in pesos, written as in the agent's message)
    lines = [f"*{{n}}. {fmt.short_name(hotel['hotel_name'])}*", "", f"💰 *{money(total)}* en total" + ("" if package or not hotel.get("taxes_included") else " (impuestos incluidos)"), pk._hotel_line(hotel)]
    if package and legs:
        lines += [""] + fmt.flight_block(legs, request["checkIn"], request["checkOut"], compact=False)
    if hotel.get("notice"):
        lines += ["", hotel["notice"]]
    if not hotel["free_cancellation"]:
        lines += ["", "Esta tarifa de hotel no tiene cancelación gratis."]
    return lines


def build(request: dict, result: dict, *, hoteldo_host: str | None = None) -> dict:
    """The page's data: `{title, subtitle, searched, flight, options: [...]}`; each option has its platform, its price for the whole party, its commission, its flight and the block of text for the client. Packages
    take, from each platform, its CHEAPEST flight that meets what was asked (or the flights that exist when none does, flagged); a hotel that two platforms offer is one row with the cheaper price and `also` the other."""
    package = request["mode"] == "packages"
    party = request["adults"] + len(request["childAges"])
    nights = (date.fromisoformat(request["checkOut"]) - date.fromisoformat(request["checkIn"])).days
    rows: dict[str, dict] = {}
    counts = []
    for name, source in pk._sources(result):
        hotels, flights = pk._inputs(request, source)
        relaxed = False
        if package and hotels and not flights:
            hotels, flights = pk._inputs(request, source, relax=True)
            relaxed = bool(flights)
        counts.append((name, len(source.get("hotels") or [])))
        if not hotels or (package and not flights):
            continue
        legs, delta = (min(flights, key=lambda f: f[1]) if package else ([], 0.0))
        for hotel in hotels:
            if package and (hotel["price_basis"] != "per_person" or hotel["price_currency"] != "MXN"):
                continue
            total = round(hotel["price_client"] * party) + delta if package else hotel["price_client"]
            commission = hotel["commission_amount"] * party if package else hotel["commission_amount"]
            key = pk.hid({"hotel": hotel})
            row = {"name": hotel["hotel_name"], "short": fmt.short_name(hotel["hotel_name"]), "platform": name, "stars": hotel["stars"], "board": (hotel["board"] or "").lower(), "rating": hotel.get("rating"),
                   "free_cancellation": hotel["free_cancellation"], "total": total, "per_person": round(total / party) if package else None, "commission": round(commission),
                   "currency": hotel["price_currency"], "photos": [_thumb(r) for r in photo_collage.clean(hotel.get("photos"), 1)], "flight": _flight_short(legs, request["checkIn"], request["checkOut"]) if package else "",
                   "unconfirmed": relaxed, "block": _client_block(request, hotel, total, legs, package), "also": []}
            kept = rows.get(key)
            if kept is None:
                rows[key] = row
            elif row["total"] < kept["total"]:
                row["also"] = kept["also"] + [[kept["platform"], kept["total"]]]
                rows[key] = row
            else:
                kept["also"].append([name, row["total"]])
    options = sorted(rows.values(), key=lambda r: (r["total"], r["name"]))
    for i, option in enumerate(options):
        option["id"] = i
    common = max({o["flight"] for o in options if o["flight"]}, key=lambda f: sum(1 for o in options if o["flight"] == f), default="")
    for option in options:
        option["flight_differs"] = bool(option["flight"]) and option["flight"] != common
    when = f"{pq._date_range(request['checkIn'], request['checkOut'])} · {nights} noches · {pk._who(request)}"
    searched = "Busqué en " + (", ".join(f"{n} ({c})" for n, c in counts[:-1]) + " y " + f"{counts[-1][0]} ({counts[-1][1]})" if len(counts) > 1 else f"{counts[0][0]} ({counts[0][1]})") + "." if counts else ""
    head = [f"Hola, estas son las opciones de {'paquete de vuelo y hotel' if package else 'hotel'} para {request['destination']}", when]
    return {"title": f"{request['destination']} · {pq._date_range(request['checkIn'], request['checkOut'])}", "subtitle": pk._who(request) + (f" · {pq.describe_all_filters(request['filters'])}" if request.get("filters") else ""),
            "searched": searched, "common_flight": common, "head": head, "foot": "Precios vigentes hoy; se confirman al reservar." + (" La parte aérea no es reembolsable ni transferible." if package else ""),
            "platforms": [n for n, _ in counts], "homes": {"HotelDO": f"https://{hoteldo_host}/" if hoteldo_host else "", **PLATFORM_HOME}, "options": options, "package": package}


def render(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return PAGE.replace("__TITLE__", escape(data["title"])).replace("__DATA__", payload)


EXPIRED = """<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Opciones</title>
<body style="font:16px system-ui;padding:32px 20px;max-width:480px;margin:auto;color:#17181c"><h2>Esta lista ya no está vigente</h2><p>Pasaron más de 6 horas o el enlace no es válido. Pídele a Voyage la búsqueda otra vez.</p></body></html>"""


PAGE = r"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>__TITLE__</title>
<style>
:root{--bg:#f6f4f2;--card:#fff;--ink:#17181c;--mute:#6f727b;--line:#ebe8e5;--rose:#e11d48;--sel:#fff5f7}
@media (prefers-color-scheme:dark){:root{--bg:#121316;--card:#1b1d22;--ink:#eceef3;--mute:#9a9ea8;--line:#2a2d34;--sel:#2a1820}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.3 system-ui,Segoe UI,sans-serif}
.top{background:var(--card);border-bottom:1px solid var(--line);padding:14px max(16px,env(safe-area-inset-left))}.top h1{margin:0;font-size:19px}.top p{margin:2px 0 0;color:var(--mute);font-size:13px}
.wrap{display:grid;grid-template-columns:minmax(0,1fr) 380px;gap:20px;padding:14px max(16px,env(safe-area-inset-left));max-width:1320px;margin:0 auto;align-items:start}
.note{color:var(--mute);font-size:12.5px;margin:0 0 8px}
.chips{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:0 0 10px}.chip{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;padding:6px 12px;font:13px system-ui;cursor:pointer}.chip.on{background:var(--ink);color:var(--bg);border-color:var(--ink)}
select.chip{padding-right:6px}
.list{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
.row{display:grid;grid-template-columns:24px 52px minmax(0,1fr) 84px 104px 92px 74px;gap:12px;align-items:center;padding:9px 14px;border-bottom:1px solid var(--line);cursor:pointer}.row:last-child{border:0}
.row.sel{background:var(--sel)}.ck{width:20px;height:20px;border:2px solid #c3c4cb;border-radius:6px;display:grid;place-items:center;font-size:13px;color:#fff}.sel .ck{background:var(--rose);border-color:var(--rose)}
.th{width:52px;height:38px;border-radius:6px;background:#d9d6d2 center/cover no-repeat}.nm b{display:block;font-size:14.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.nm small{color:var(--mute);font-size:12.5px;display:block}
.pl{font-size:12px;font-weight:650;border-radius:999px;padding:3px 9px;text-align:center}.pl.HotelDO{background:#e8f0fe;color:#1a56c4}.pl.Xiinbal{background:#fff1e0;color:#b45309}.pl.Travel{background:#e8f6ee;color:#0b6b57}
.pr{text-align:right}.pr b{font-size:16px;display:block}.pr small{color:var(--mute);font-size:12px}.cm{color:var(--mute);font-size:12.5px;text-align:right}
.op{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:8px;padding:6px 8px;font:600 12.5px system-ui;text-decoration:none;text-align:center}
.side{position:sticky;top:12px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}.side h2{margin:0 0 2px;font-size:15px}.side p{margin:0 0 8px;color:var(--mute);font-size:12.5px}
.msg{background:#e8f5df;color:#17181c;border-radius:10px;padding:12px;font-size:12.5px;line-height:1.45;white-space:pre-wrap;max-height:420px;overflow:auto;min-height:60px}
.btn{width:100%;margin-top:10px;background:var(--rose);color:#fff;border:0;border-radius:10px;padding:12px;font:600 14px system-ui;cursor:pointer}.btn[disabled]{opacity:.45;cursor:default}
.empty{padding:24px;text-align:center;color:var(--mute)}
@media (max-width:900px){.wrap{grid-template-columns:1fr;padding-bottom:110px}.row{grid-template-columns:22px 44px minmax(0,1fr) 92px;gap:10px}.row .pl,.row .cm,.row .op{display:none}.row .nm small.pf{display:block}
 .side{position:fixed;left:0;right:0;bottom:0;top:auto;border-radius:16px 16px 0 0;z-index:10;padding:10px 14px}.side .msg,.side p{display:none}.side.open{top:70px;display:flex;flex-direction:column}.side.open .msg,.side.open p{display:block;flex:1}
 .side .sum{display:flex;justify-content:space-between;align-items:center;gap:10px}.side.open .sum{margin-bottom:8px}}
.sum{display:none}.mp{display:none}@media (max-width:900px){.sum{display:flex}.side h2{display:none}.side:not(.open) #copy{display:none}.mp{display:block;font-weight:650;color:var(--ink)!important}.nm b{white-space:normal}}
</style></head><body>
<div class="top"><h1 id="t"></h1><p id="s"></p></div>
<div class="wrap"><div><p class="note" id="sr"></p><div class="chips" id="chips"></div><div class="list" id="list"></div></div>
<div class="side" id="side"><div class="sum"><div><b id="cnt">0 elegidas</b><div style="font-size:12px;color:var(--mute)">Un solo texto para tu cliente</div></div><button class="btn" style="width:auto;margin:0;padding:10px 14px" id="toggle">Ver y copiar</button></div>
<h2 id="h2">0 elegidas · texto para tu cliente</h2><p>Sin comisión. Se copia a WhatsApp.</p><div class="msg" id="msg">Marca hoteles en la lista.</div><button class="btn" id="copy" disabled>Copiar para WhatsApp</button></div></div>
<script>
const D=__DATA__;const $=(i)=>document.getElementById(i);const sel=new Set();const f={platform:"Todas",board:null,refund:false,sort:"price"};
const money=(n,c)=>"$"+Math.round(n).toLocaleString("es-MX")+(c&&c!=="MXN"?" "+c:"");
$("t").textContent=D.title;$("s").textContent=D.subtitle+(D.common_flight?" · "+D.common_flight.split(" · ")[0]:"");$("sr").textContent=D.searched+" "+D.options.length+" opciones, de la más barata.";
const boards=[...new Set(D.options.map(o=>o.board).filter(Boolean))];
function chips(){const c=$("chips");c.textContent="";const mk=(label,on,fn)=>{const b=document.createElement("button");b.className="chip"+(on?" on":"");b.textContent=label;b.onclick=fn;c.append(b)};
["Todas",...D.platforms].forEach(p=>mk(p,f.platform===p,()=>{f.platform=p;draw()}));boards.slice(0,3).forEach(b=>mk(b[0].toUpperCase()+b.slice(1),f.board===b,()=>{f.board=f.board===b?null:b;draw()}));
mk("Reembolsable",f.refund,()=>{f.refund=!f.refund;draw()});const s=document.createElement("select");s.className="chip";[["price","Ordenar: precio"],["comm","Ordenar: comisión"],["stars","Ordenar: calificación"]].forEach(([v,l])=>{const o=document.createElement("option");o.value=v;o.textContent=l;s.append(o)});s.value=f.sort;s.onchange=()=>{f.sort=s.value;draw()};c.append(s)}
function visible(){let a=D.options.filter(o=>(f.platform==="Todas"||o.platform===f.platform||o.also.some(x=>x[0]===f.platform))&&(!f.board||o.board===f.board)&&(!f.refund||o.free_cancellation));
if(f.sort==="comm")a=a.slice().sort((x,y)=>y.commission-x.commission);if(f.sort==="stars")a=a.slice().sort((x,y)=>(y.rating||0)-(x.rating||0));return a}
function row(o){const r=document.createElement("div");r.className="row"+(sel.has(o.id)?" sel":"");
const th=document.createElement("div");th.className="th";if(o.photos[0])th.style.backgroundImage="url('"+o.photos[0]+"')";
const nm=document.createElement("div");nm.className="nm";const b=document.createElement("b");b.textContent=o.short;const sm=document.createElement("small");sm.textContent=[o.stars?o.stars+"★":"",o.board,o.rating!=null?"Calificación "+Number(o.rating).toFixed(1):"",o.free_cancellation?"Cancelación gratis":""].filter(Boolean).join(" · ");nm.append(b,sm);
if(o.flight_differs){const x=document.createElement("small");x.textContent="✈️ "+o.flight;nm.append(x)}if(o.unconfirmed){const x=document.createElement("small");x.style.color="#b45309";x.textContent="⚠️ No pude confirmar que su vuelo cumpla lo que pediste";nm.append(x)}
const mp=document.createElement("small");mp.className="mp";mp.textContent=o.platform+(o.commission>0?" · 🧾 "+money(o.commission):"");nm.append(mp);
if(o.also.length){const x=document.createElement("small");x.textContent="También en "+o.also.map(a=>a[0]+" por "+money(a[1],o.currency)).join(", ");nm.append(x)}
const ck=document.createElement("div");ck.className="ck";ck.textContent=sel.has(o.id)?"✓":"";
const pl=document.createElement("span");pl.className="pl "+o.platform;pl.textContent=o.platform;
const pr=document.createElement("div");pr.className="pr";const pb=document.createElement("b");pb.textContent=money(o.total,o.currency);const ps=document.createElement("small");ps.textContent=o.per_person?money(o.per_person)+" p/p":"total";pr.append(pb,ps);
const cm=document.createElement("span");cm.className="cm";cm.textContent=o.commission>0?"🧾 "+money(o.commission):"";
const op=document.createElement("a");op.className="op";op.textContent="Abrir ↗";op.target="_blank";op.rel="noopener";const home=D.homes[o.platform];if(home){op.href=home;op.onclick=e=>e.stopPropagation()}else op.style.display="none";
r.append(ck,th,nm,pl,pr,cm,op);
r.onclick=()=>{sel.has(o.id)?sel.delete(o.id):sel.add(o.id);draw()};return r}
function text(){const picked=D.options.filter(o=>sel.has(o.id));if(!picked.length)return"";const lines=[...D.head,""];picked.forEach((o,i)=>{o.block.forEach(l=>lines.push(l.replace("{n}",i+1)));lines.push("")});
lines.push(D.foot);return lines.join("\n")}
function draw(){chips();const l=$("list");l.textContent="";const v=visible();if(!v.length){const e=document.createElement("div");e.className="empty";e.textContent="Ninguna opción con esos filtros.";l.append(e)}v.forEach(o=>l.append(row(o)));
const n=sel.size;$("cnt").textContent=n+(n===1?" elegida":" elegidas");$("h2").textContent=n+(n===1?" elegida":" elegidas")+" · texto para tu cliente";$("msg").textContent=n?text():"Marca hoteles en la lista.";$("copy").disabled=!n}
$("copy").onclick=async()=>{const t=text();try{await navigator.clipboard.writeText(t);$("copy").textContent="Copiado. Pégalo en WhatsApp."}catch(e){const r=document.createRange();r.selectNodeContents($("msg"));getSelection().removeAllRanges();getSelection().addRange(r);$("copy").textContent="Selecciona y copia el texto"}setTimeout(()=>{$("copy").textContent="Copiar para WhatsApp"},2500)};
$("toggle").onclick=()=>{const s=$("side");s.classList.toggle("open");$("toggle").textContent=s.classList.contains("open")?"Volver":"Ver y copiar"};
draw();
</script></body></html>"""
