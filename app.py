from flask import Flask, render_template, request, jsonify, send_file, session, redirect, url_for, g, abort
from dotenv import load_dotenv
import os
import io
import threading
from datetime import datetime, timedelta
from functools import wraps
from twilio.rest import Client as TwilioClient
from twilio.twiml.messaging_response import MessagingResponse
from werkzeug.security import check_password_hash
from flask_cors import CORS
import stripe

load_dotenv(override=True)

stripe.api_key = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
STRIPE_PRICE_BASIC = os.getenv("STRIPE_PRICE_BASIC", "")  # $699 MXN plan
STRIPE_PRICE_PRO = os.getenv("STRIPE_PRICE_PRO", "")      # $999 MXN plan

from chat import TravelAgent
from db import (init_db, load_conversation, save_conversation, load_all_conversations,
                log_error, load_errors, clear_errors, delete_conversation, get_conversation_tenant_id,
                get_tenant, get_tenant_by_email, get_tenant_by_twilio_phone,
                get_tenant_by_slug, list_tenants, create_tenant, update_tenant,
                crear_extraccion, get_extraccion, listar_extracciones,
                confirmar_extraccion, descartar_extraccion, listar_ventas,
                metricas_extraccion, guardar_borrador, calidad_extraccion,
                listar_documentos, get_documento, eliminar_documento,
                encolar_mensaje, reclamar_lote, marcar_bienvenida,
                get_vendedor_por_whatsapp, crear_vendedor, listar_vendedores,
                get_vendedor)
# Supplier integration. search_hotels routes between TravelgateX (API),
# TravelInn browser scraper, and mock data depending on what credentials
# are configured. The browser scraper itself is imported lazily inside
# suppliers.py so the module loads even when playwright isn't installed.
from suppliers import search_hotels

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", os.urandom(24).hex())
CORS(app, supports_credentials=True, origins=[
    "http://localhost:3000",
    "http://localhost:3001",
    os.getenv("FRONTEND_URL", ""),
])
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = False
agent = TravelAgent()
init_db()


# ═══════════════════════════════════
# AUTH & TENANT HELPERS
# ═══════════════════════════════════

def require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("authenticated"):
            if request.is_json:
                return jsonify({"error": "Unauthorized"}), 401
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


def require_admin(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("is_admin"):
            return jsonify({"error": "Forbidden"}), 403
        return f(*args, **kwargs)
    return decorated


def get_current_tenant():
    """Get current tenant from session, cached in g."""
    if hasattr(g, '_tenant'):
        return g._tenant
    tenant_id = session.get("tenant_id")
    if not tenant_id:
        return None
    g._tenant = get_tenant(tenant_id)
    return g._tenant


def get_tenant_id():
    """Get current tenant_id from session."""
    return session.get("tenant_id")


def verify_tenant_access(session_id):
    """Verify the logged-in tenant owns this conversation. Returns True
    if access is allowed, aborts with 403 if not. Call this in every
    endpoint that takes a session_id before touching conversation data."""
    tid = get_tenant_id()
    if not tid:
        abort(403)
    owner = get_conversation_tenant_id(session_id)
    # Allow if: conversation doesn't exist yet (will be created with
    # this tenant), or conversation belongs to this tenant.
    if owner is not None and owner != tid:
        abort(403)
    return True


# ═══════════════════════════════════
# TWILIO CLIENT CACHE (per-tenant)
# ═══════════════════════════════════

_twilio_clients = {}


def get_twilio_client(tenant):
    """Get or create a cached Twilio client for a tenant."""
    if not tenant:
        return None
    key = tenant["id"]
    if key not in _twilio_clients:
        sid = tenant.get("twilio_account_sid", "")
        token = tenant.get("twilio_auth_token", "")
        if sid and token:
            _twilio_clients[key] = TwilioClient(sid, token)
        else:
            return None
    return _twilio_clients[key]


def send_whatsapp_message(to_number, message, tenant, media_url=None):
    """Send a WhatsApp message via the tenant's Twilio account.

    `media_url` adjunta un archivo. Tiene que ser una dirección que Twilio
    pueda abrir sin sesión: por eso los documentos se sirven con una liga
    firmada en `/d/<token>` y no por la ruta del panel, que pide cuenta.
    """
    client = get_twilio_client(tenant)
    if not client:
        print(f"No Twilio client for tenant {tenant.get('id') if tenant else 'None'}", flush=True)
        return
    from_number = tenant.get("twilio_phone", "") or ""
    if from_number and not from_number.startswith("whatsapp:"):
        from_number = "whatsapp:" + from_number.lstrip("+")
        if not from_number.startswith("whatsapp:+"):
            from_number = "whatsapp:+" + from_number[len("whatsapp:"):]
    try:
        extra = {"media_url": [media_url]} if media_url else {}
        msg = client.messages.create(
            body=message,
            from_=from_number,
            to=to_number,
            **extra,
        )
        print(f"Twilio send: sid={msg.sid} status={msg.status} from={from_number} to={to_number}", flush=True)
    except Exception as e:
        print(f"Twilio send error: {e} from={from_number} to={to_number}", flush=True)


def notify_agents(message, tenant):
    """Send WhatsApp notification to tenant's agent numbers.

    APAGADO desde el 2026-09-22 (AGENT_WHATSAPP_ALERTS=1 para revivirlo).

    No funciona y no puede funcionar así: WhatsApp abre su ventana de 24h
    por conversación. Cuando un cliente escribe al número de la agencia se
    abre la ventana DE ESE CLIENTE; el aviso al agente es otra conversación
    y solo se podría entregar si el agente le hubiera escrito al número de
    su propia agencia en las últimas 24 horas, cosa que nadie hace. De ahí
    los `undelivered` con error 63016 en el log de Twilio, todos los días.

    Parecía funcionar en pruebas porque quien probaba escribía desde los dos
    lados, y eso mantenía la ventana abierta.

    La salida de verdad es una plantilla aprobada por Meta, que sí puede
    iniciar conversación. Mientras tanto el panel ya avisa en vivo, así que
    esto solo generaba ruido y gasto.
    """
    if os.getenv("AGENT_WHATSAPP_ALERTS", "0").strip().lower() not in ("1", "true", "yes"):
        return
    numbers = [n.strip() for n in (tenant.get("notify_numbers", "") or "").split(",") if n.strip()]
    for number in numbers:
        try:
            send_whatsapp_message(number, message, tenant)
        except Exception as e:
            print(f"Notify error to {number}: {e}")


# ═══════════════════════════════════
# SUPPLIER AUTO-SEARCH (browser-agent integration)
# ═══════════════════════════════════
#
# Lifted verbatim from the dev branch. When the bot extracts a
# quote_request, this kicks off a background thread that calls
# suppliers.search_hotels(quote_request). The result is stored in
# the conversation under "supplier_results" so the agent panel can
# read it via /api/supplier-results/<sid>.
#
# Status flow: searching -> done | error
# Gated per-tenant by tenant.auto_scrape_enabled (default false).

_AUTO_SEARCH_TIMEOUT_SEC = 600  # hard ceiling — the UI hangs indefinitely
                                 # on "searching" if a scraper wedges. Past
                                 # this mark we abandon the run and flip to
                                 # "error" so the agent can click Volver a
                                 # buscar again. Normal runs finish in ~3-5 min.


def _heal_stale_searching(convo, session_id, tenant_id=None):
    """If a conversation has supplier_status='searching' older than the
    timeout, the worker must have crashed. Flip it to 'error' so the UI
    unblocks and the agent can retry. Mutates convo in place AND persists.
    """
    if not convo or convo.get("supplier_status") != "searching":
        return convo
    started = convo.get("supplier_search_started_at")
    if not started:
        return convo
    try:
        t0 = datetime.fromisoformat(started)
    except Exception:
        return convo
    age = (datetime.now() - t0).total_seconds()
    if age > _AUTO_SEARCH_TIMEOUT_SEC:
        print(f"[watchdog] Healing stale searching on {session_id} (age={age:.0f}s)", flush=True)
        convo["supplier_status"] = "error"
        convo.setdefault("supplier_results", {"results": [], "errors": [
            f"Búsqueda excedió {_AUTO_SEARCH_TIMEOUT_SEC}s (worker crashed)."
        ], "source": "error"})
        try:
            save_conversation(session_id, convo, tenant_id=tenant_id)
        except Exception:
            pass
    return convo


_SEARCH_CACHE_TTL_SEC = 300  # 5 min — within this window the same
                              # destination+dates+pax quote replays cached
                              # results instead of re-scraping. Huge speedup
                              # for accidental double-clicks and back-to-back
                              # leads for the same trip.


def _quote_cache_key(q):
    """Canonical key for cache matching. Ignores client name / preferencias."""
    return (
        (q.get("destino") or "").strip().lower(),
        q.get("fecha_ida") or q.get("fecha_inicio") or "",
        q.get("fecha_vuelta") or q.get("fecha_fin") or "",
        int(q.get("adultos") or 0),
        int(q.get("ninos") or 0),
        (q.get("categoria_hotel") or "").strip().lower(),
        (q.get("tipo") or "").strip().lower(),
        (q.get("ciudad_salida") or "").strip().lower(),
    )


def _find_cached_results(quote_request, tenant_id=None):
    """Return cached (ranked, raw, stats) if an identical quote finished
    within _SEARCH_CACHE_TTL_SEC. Else None."""
    try:
        key = _quote_cache_key(quote_request)
        for sid, convo in load_all_conversations(tenant_id=tenant_id).items():
            if convo.get("supplier_status") != "done":
                continue
            other_q = convo.get("quote_request") or {}
            if _quote_cache_key(other_q) != key:
                continue
            ts = convo.get("supplier_searched_at")
            if not ts:
                continue
            age = (datetime.now() - datetime.fromisoformat(ts)).total_seconds()
            if age > _SEARCH_CACHE_TTL_SEC:
                continue
            raw = convo.get("supplier_raw") or {}
            if not (raw.get("results") or []):
                continue
            print(f"[cache] HIT from {sid} (age={age:.0f}s) for {quote_request.get('destino')}", flush=True)
            return (
                convo.get("supplier_results") or [],
                raw,
                convo.get("supplier_stats") or {},
                convo.get("supplier_whatsapp") or "",
            )
    except Exception as e:
        print(f"[cache] lookup failed: {e}", flush=True)
    return None


def _auto_search_suppliers(session_id, quote_request, tenant_id=None):
    """Background task: search suppliers and store results in conversation."""
    try:
        convo = load_conversation(session_id)
        if convo:
            convo["supplier_status"] = "searching"
            # Timestamp so the watchdog (below) and any read endpoints can
            # detect a stale "searching" left over from a crashed worker.
            convo["supplier_search_started_at"] = datetime.now().isoformat()
            save_conversation(session_id, convo, tenant_id=tenant_id)

        # Cache hit — short-circuit the whole scrape.
        cached = _find_cached_results(quote_request, tenant_id=tenant_id)
        if cached:
            ranked_results, raw, stats, whatsapp_msg = cached
            convo = load_conversation(session_id)
            if convo:
                convo["supplier_results"] = ranked_results
                convo["supplier_raw"] = raw
                convo["supplier_whatsapp"] = whatsapp_msg
                convo["supplier_stats"] = {**stats, "cache_hit": True}
                convo["supplier_status"] = "done"
                convo["supplier_searched_at"] = datetime.now().isoformat()
                save_conversation(session_id, convo, tenant_id=tenant_id)
                print(f"Cache hit for {session_id}: {len(ranked_results)} ranked", flush=True)
            return

        print(f"Auto-searching suppliers for {session_id}...", flush=True)
        import traceback
        try:
            from providers.orchestrator import multi_provider_search
            from providers.intelligence import process_results

            # Smart provider selection based on what the customer needs
            tipo = (quote_request.get("tipo") or "").lower()
            ciudad_salida = (quote_request.get("ciudad_salida") or "").strip()
            flights_only = "solo vuelo" in tipo or "only flight" in tipo or (
                "vuelo" in tipo and not any(k in tipo for k in ("hotel", "paquete", "todo incluido", "hospedaje"))
            )
            needs_flights = flights_only or bool(ciudad_salida) or any(
                k in tipo for k in ("vuelo", "flight", "paquete", "transporte")
            )

            # Provider ordering. For the dynamic package path
            # (needs_flights) HotelDO goes first so its results populate
            # the UI earliest — with per-rate commits Xiinbal is often
            # the long tail and TravelInn is mid. Same reasoning for
            # flights-only. Pure-hotel path keeps the prior order.
            if flights_only:
                providers = ["hoteldo", "travelinn"]
            elif needs_flights:
                providers = ["hoteldo", "travelinn", "xiinbal"]
            else:
                providers = ["travelinn", "xiinbal", "azabache", "hoteldo"]

            # HotelDO only works through the Mexican VPS (Railway's
            # datacenter IP is blocked by the portal). Before
            # including it in the cycler, verify the VPS is reachable
            # and the local cookies aren't expired. If both paths
            # would fail, skip HotelDO entirely so it doesn't linger
            # in "Buscando opciones en..." only to return 0 results.
            import os as _os
            hoteldo_vps_url = _os.getenv("HOTELDO_VPS_URL", "").strip()
            hoteldo_vps_token = _os.getenv("HOTELDO_VPS_TOKEN", "").strip()
            hoteldo_disabled = _os.getenv("HOTELDO_DISABLED", "").strip().lower() in ("1", "true", "yes")

            def _hoteldo_healthy():
                if hoteldo_disabled:
                    return False, "HOTELDO_DISABLED"
                # When Steel.dev (or Surfsky) is the primary browser path,
                # HotelDO runs entirely in the cloud — no local VPS / tunnel
                # required. Skip the VPS probe so a dead cloudflared URL
                # doesn't knock HotelDO out of the provider rotation.
                if _os.getenv("HOTELDO_USE_STEEL", "").strip().lower() in ("1", "true", "yes"):
                    return True, "Steel.dev enabled"
                if _os.getenv("HOTELDO_USE_SURFSKY", "").strip().lower() in ("1", "true", "yes") \
                        and _os.getenv("SURFSKY_API_TOKEN", "").strip():
                    return True, "Surfsky enabled"
                if not (hoteldo_vps_url and hoteldo_vps_token):
                    return False, "no VPS URL/token"
                # Quick TCP/DNS probe — 3s timeout so we don't block
                # the whole search if VPS is unreachable.
                try:
                    import requests as _rq
                    resp = _rq.get(
                        f"{hoteldo_vps_url.rstrip('/')}/health",
                        timeout=3,
                        headers={"Authorization": f"Bearer {hoteldo_vps_token}"},
                    )
                    if resp.status_code == 200:
                        return True, "VPS healthy"
                    return False, f"VPS /health returned {resp.status_code}"
                except Exception as e:
                    return False, f"VPS unreachable ({type(e).__name__})"

            if "hoteldo" in providers:
                ok, reason = _hoteldo_healthy()
                if not ok:
                    print(f"[Provider filter] Skipping HotelDO: {reason}", flush=True)
                    providers = [p for p in providers if p != "hoteldo"]

            print(f"[Provider filter] mode={'flights' if flights_only else 'packages' if needs_flights else 'hotels'} -> {providers}", flush=True)

            # Publish the initial per-provider status so the UI can show
            # live progress (pending → ok/failed). The frontend uses this
            # to filter the "Buscando opciones en..." chip row.
            c_init = load_conversation(session_id)
            if c_init:
                c_init["supplier_provider_status"] = {p: "pending" for p in providers}
                save_conversation(session_id, c_init, tenant_id=tenant_id)

            # Capture this search's start time so streaming callbacks and the
            # final save can detect if the agent clicked Detener in the meantime.
            search_started_iso = datetime.now().isoformat()

            def _was_cancelled(c):
                """True if the agent clicked Detener AFTER this search began."""
                cancelled = c.get("supplier_cancelled_at") if c else None
                if not cancelled:
                    return False
                try:
                    return datetime.fromisoformat(cancelled) >= datetime.fromisoformat(search_started_iso)
                except Exception:
                    return False

            # Streaming callback: as each provider finishes, re-run dedup+AI
            # on the accumulated results and persist, so the agent's UI shows
            # partial results live instead of waiting for all providers.
            def _on_provider_done(name, provider_results, provider_errors, all_so_far, errors_so_far):
                try:
                    c = load_conversation(session_id)
                    if not c:
                        return
                    if _was_cancelled(c):
                        print(f"[stream] {name} finished but search was cancelled — skipping update", flush=True)
                        return
                    partial_raw = {
                        "source": "multi",
                        "results": all_so_far,
                        "errors": errors_so_far,
                        "providers_searched": providers,
                    }
                    processed_partial = process_results(partial_raw, quote_request, max_results=20)
                    c["supplier_results"] = processed_partial.get("ranked", [])
                    c["supplier_raw"] = partial_raw
                    c["supplier_stats"] = {**processed_partial.get("stats", {}), "streaming": True}
                    # Update this provider's live status so the UI can
                    # drop failed providers from the "Buscando en..."
                    # list. Empty results (count 0) are treated as
                    # failed too — a provider that returned nothing
                    # contributes zero to the ranked list, so showing
                    # its name as "ok" in the UI just misleads the
                    # agent into thinking more results are coming.
                    pstatus = c.get("supplier_provider_status") or {}
                    pstatus[name] = (
                        "failed" if (provider_errors or not provider_results) else "ok"
                    )
                    c["supplier_provider_status"] = pstatus
                    # Keep status=searching so UI shows spinner + partial list.
                    c["supplier_status"] = "searching"
                    save_conversation(session_id, c, tenant_id=tenant_id)
                    print(f"[stream] {name} done → {len(all_so_far)} total, {len(processed_partial.get('ranked', []))} ranked", flush=True)
                except Exception as e:
                    print(f"[stream] persist failed after {name}: {e}", flush=True)

            # Hard timeout wrapper so a wedged scraper can't leave the UI
            # stuck on "Buscando" forever.
            from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="supplier-search") as ex:
                fut = ex.submit(
                    multi_provider_search,
                    quote_request,
                    providers=providers,
                    on_provider_done=_on_provider_done,
                )
                try:
                    results = fut.result(timeout=_AUTO_SEARCH_TIMEOUT_SEC)
                except FuturesTimeout:
                    print(
                        f"[watchdog] multi_provider_search exceeded "
                        f"{_AUTO_SEARCH_TIMEOUT_SEC}s for {session_id} — marking error",
                        flush=True,
                    )
                    raise TimeoutError(
                        f"Búsqueda excedió {_AUTO_SEARCH_TIMEOUT_SEC}s. Intenta de nuevo."
                    )
            # Fall back to legacy search_hotels (mock) if all providers returned nothing.
            # SKIP the fallback when ANY provider is disabled via *_DISABLED env —
            # explicit disable means "don't run this scraper at all", but the
            # legacy fallback bypasses the orchestrator and would re-fire
            # disabled providers (notably TravelInn through search_hotels) which
            # defeats the debug toggle.
            any_disabled = any(
                os.getenv(f"{name}_DISABLED", "").strip().lower() in ("1", "true", "yes")
                for name in ("HOTELDO", "XIINBAL", "TRAVELINN", "AZABACHE")
            )
            if not results.get("results") and not any_disabled:
                print("All providers returned 0 results — falling back to search_hotels", flush=True)
                results = search_hotels(quote_request)
            elif not results.get("results") and any_disabled:
                print("All enabled providers returned 0 — fallback skipped (a *_DISABLED env is active)", flush=True)
        except Exception as search_err:
            print(f"multi_provider_search CRASHED: {search_err}", flush=True)
            traceback.print_exc()
            raise

        # Run intelligence layer: dedup, AI rank, format
        try:
            from providers.intelligence import process_results
            processed = process_results(results, quote_request, max_results=20)
            ranked_results = processed.get("ranked", [])
            whatsapp_msg = processed.get("whatsapp_message", "")
            stats = processed.get("stats", {})
            print(
                f"Intelligence: {stats.get('total_raw',0)} raw → "
                f"{stats.get('total_deduped',0)} deduped → "
                f"{stats.get('total_ranked',0)} ranked",
                flush=True,
            )
        except Exception as intel_err:
            print(f"Intelligence layer failed: {intel_err} — using raw results", flush=True)
            ranked_results = results.get("results", [])[:10]
            whatsapp_msg = ""
            stats = {}

        convo = load_conversation(session_id)
        if convo and _was_cancelled(convo):
            print(f"Search for {session_id} completed but was cancelled — not overwriting state", flush=True)
            return
        if convo:
            convo["supplier_results"] = ranked_results
            convo["supplier_raw"] = results
            convo["supplier_whatsapp"] = whatsapp_msg
            convo["supplier_stats"] = stats
            convo["supplier_status"] = "done"
            searched_at = datetime.now().isoformat()
            convo["supplier_searched_at"] = searched_at
            # Force-close any provider still marked "pending" at the
            # end of the search. Without this, a provider whose
            # on_provider_done callback never fired (timed out, hung,
            # threw before saving) stays "pending" forever and the
            # UI keeps it in the "Buscando opciones en..." cycler.
            pstatus = convo.get("supplier_provider_status") or {}
            for p, s in list(pstatus.items()):
                if s == "pending":
                    pstatus[p] = "failed"
            convo["supplier_provider_status"] = pstatus

            # Snapshot this search so the agent can time-travel later.
            # Cap at 10 entries (oldest drops off) to keep the conversation
            # JSON manageable — typical snapshot is 50-200 KB.
            history = convo.get("search_history") or []
            history.append({
                "ts": searched_at,
                "quote_request": convo.get("quote_request") or {},
                "supplier_raw": results,
                "supplier_results": ranked_results,
                "supplier_stats": stats,
            })
            convo["search_history"] = history[-10:]

            save_conversation(session_id, convo, tenant_id=tenant_id)
            print(
                f"Supplier search done for {session_id}: "
                f"{len(ranked_results)} ranked options "
                f"(source: {results.get('source', 'unknown')})",
                flush=True,
            )
    except Exception as e:
        print(f"Supplier search error for {session_id}: {e}", flush=True)
        try:
            convo = load_conversation(session_id)
            if convo:
                convo["supplier_status"] = "error"
                convo["supplier_results"] = {
                    "results": [],
                    "errors": [str(e)],
                    "source": "error",
                }
                # Same cleanup as the success path — prevent stale
                # "pending" entries from leaving providers stuck in
                # the UI's "Buscando..." list.
                pstatus = convo.get("supplier_provider_status") or {}
                for p, s in list(pstatus.items()):
                    if s == "pending":
                        pstatus[p] = "failed"
                convo["supplier_provider_status"] = pstatus
                save_conversation(session_id, convo, tenant_id=tenant_id)
        except Exception:
            pass


def scrapers_enabled():
    """Interruptor global del área de scrapers.

    Los scrapers quedaron en backlog el 2026-09-22: sus cookies llevan meses
    muertas y los portales cambiaron. Mientras tanto, cualquier disparo
    AUTOMÁTICO —el cron externo de health-check y la búsqueda que arranca
    sola cuando un cliente pide cotización— solo gasta sesiones de navegador
    y falla. Este interruptor los apaga a los dos desde un único lugar.

    No bloquea la búsqueda que un agente dispara a mano desde el panel: ahí
    hay una persona decidiendo, y es como se probará el día que se retomen.

    Para reactivarlos: SCRAPERS_ENABLED=1 en Railway.
    """
    return os.getenv("SCRAPERS_ENABLED", "0").strip().lower() in ("1", "true", "yes")


def _maybe_kick_supplier_search(tenant, session_id, quote_request):
    """Fire the background supplier search ONLY if the tenant has
    auto_scrape_enabled. Centralized so both the web chat and the
    WhatsApp webhook can call this without duplicating the gate.
    """
    if not scrapers_enabled():
        return
    if not tenant or not tenant.get("auto_scrape_enabled"):
        return
    import threading
    threading.Thread(
        target=_auto_search_suppliers,
        args=(session_id, quote_request, tenant.get("id")),
        daemon=True,
    ).start()


# ═══════════════════════════════════
# BACKGROUND FOLLOW-UP THREAD
# ═══════════════════════════════════

def check_followups():
    """Background thread that checks for pending quotes and sends follow-up messages."""
    while True:
        import time
        time.sleep(60)
        now = datetime.now()
        for sid, convo in load_all_conversations().items():
            if not convo.get("quote_ready") or convo.get("prices_submitted"):
                continue
            requested_at = convo.get("quote_requested_at")
            if not requested_at:
                continue
            requested_time = datetime.fromisoformat(requested_at)
            elapsed = now - requested_time
            followups_sent = convo.get("followups_sent", 0)

            if elapsed > timedelta(hours=4) and followups_sent == 0:
                client_name = (convo.get("quote_request") or {}).get("nombre_cliente", "")
                name = f" {client_name}" if client_name else ""
                msg = f"Hola{name}, seguimos trabajando en tu cotización. No te hemos olvidado, te avisamos en cuanto esté lista. 😊"
                convo["history"].append({"role": "assistant", "content": msg})
                convo["followup_messages"] = convo.get("followup_messages", [])
                convo["followup_messages"].append(msg)
                convo["followups_sent"] = 1
                save_conversation(sid, convo)

            elif elapsed > timedelta(hours=24) and followups_sent == 1:
                client_name = (convo.get("quote_request") or {}).get("nombre_cliente", "")
                name = f" {client_name}" if client_name else ""
                msg = f"Hola{name}, tu cotización está tomando un poco más de lo esperado. Nuestro equipo está asegurándose de conseguirte las mejores opciones. Te tendremos noticias pronto. 🙏"
                convo["history"].append({"role": "assistant", "content": msg})
                convo["followup_messages"] = convo.get("followup_messages", [])
                convo["followup_messages"].append(msg)
                convo["followups_sent"] = 2
                save_conversation(sid, convo)


followup_thread = threading.Thread(target=check_followups, daemon=True)
followup_thread.start()


# ═══════════════════════════════════
# INTERNAL — shared-secret routes for sibling services (e.g. nightly-judge)
# ═══════════════════════════════════

@app.route("/api/internal/list-static", methods=["GET"])
def internal_list_static():
    """List files under /static/ matching a glob pattern.

    Used by the nightly-judge sibling service (running in a separate Railway
    container) to discover the debug screenshots saved here at scrape time.
    Gated by WORKER_INTERNAL_SECRET — mirrors the worker's /internal/run-task
    auth pattern. Refuses ALL calls if the env var isn't set.

    Query: ?pattern=debug_hoteldo_*.png&limit=50
    """
    expected = os.environ.get("WORKER_INTERNAL_SECRET", "")
    if not expected:
        return jsonify({"error": "internal endpoint disabled"}), 503
    if request.headers.get("X-Internal-Secret", "") != expected:
        return jsonify({"error": "bad secret"}), 401

    from pathlib import Path as _P
    pattern = request.args.get("pattern", "debug_*.png")
    # Hard cap for safety: only files inside ./static, no traversal
    if "/" in pattern or ".." in pattern:
        return jsonify({"error": "bad pattern"}), 400
    try:
        limit = max(1, min(200, int(request.args.get("limit", "50"))))
    except ValueError:
        limit = 50

    static_dir = _P("static")
    if not static_dir.exists():
        return jsonify([])
    files = []
    for p in static_dir.glob(pattern):
        if not p.is_file():
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        files.append({
            "name": p.name,
            "url": f"/static/{p.name}",
            "mtime": st.st_mtime,
            "size_bytes": st.st_size,
        })
    files.sort(key=lambda x: x["mtime"], reverse=True)
    return jsonify(files[:limit])


# ═══════════════════════════════════
# STATIC / PUBLIC ROUTES
# ═══════════════════════════════════

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/apple-touch-icon.png")
@app.route("/apple-touch-icon-precomposed.png")
@app.route("/favicon.ico")
def serve_icon():
    return send_file(os.path.join("static", "apple-touch-icon.png"), mimetype="image/png")


@app.route("/sw.js")
def serve_sw():
    from flask import make_response
    resp = make_response(send_file(os.path.join("static", "sw.js"), mimetype="application/javascript"))
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@app.route("/manifest.json")
def serve_manifest():
    return send_file(os.path.join("static", "manifest.json"), mimetype="application/json")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


@app.route("/design-preview")
def design_preview():
    return render_template("design_preview.html")


# ═══════════════════════════════════
# AUTH ROUTES
# ═══════════════════════════════════

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        # Support both form data and JSON
        if request.is_json:
            data = request.json
            email = (data.get("email") or "").strip().lower()
            password = data.get("password") or ""
        else:
            email = (request.form.get("email") or "").strip().lower()
            password = request.form.get("password") or ""
        # Dos puertas al mismo panel. La de la franquicia —una contraseña
        # por agencia, la de siempre— y la de cada persona del staff, que
        # existe porque Polaris tiene dos dueños y compartir contraseña es
        # no tener contraseña: no se le puede quitar el acceso a uno sin
        # quitárselo al otro.
        tenant = get_tenant_by_email(email)
        persona = None
        if not (tenant and check_password_hash(tenant["password_hash"], password)):
            from db import get_staff_por_email
            candidato = get_staff_por_email(email)
            if candidato and check_password_hash(candidato["password_hash"], password):
                persona = candidato
                tenant = get_tenant(candidato["tenant_id"])
            else:
                tenant = None

        if tenant:
            session["authenticated"] = True
            session["tenant_id"] = tenant["id"]
            # Administrar la plataforma es una propiedad de la PERSONA. Si
            # entró como persona manda su marca; si entró con la cuenta de
            # la agencia —camino viejo, en retirada— manda la de la agencia.
            session["is_admin"] = (
                bool(persona.get("es_plataforma")) if persona
                else tenant.get("is_admin", False)
            )
            session["tenant_name"] = tenant.get("name", "")
            # Quién entró, para que el panel sepa de quién es la sesión.
            session["vendedor_id"] = persona["id"] if persona else None
            session["vendedor_nombre"] = persona["nombre"] if persona else ""
            if request.is_json:
                return jsonify({"success": True, "tenant_name": tenant["name"], "is_admin": tenant.get("is_admin", False)})
            return redirect(url_for("agent_panel"))
        if request.is_json:
            return jsonify({"success": False, "error": "Invalid credentials"}), 401
        return render_template("login.html", error=True)
    return render_template("login.html", error=False)


@app.route("/api/auth/check", methods=["GET"])
def auth_check():
    """Check if the current session is authenticated."""
    if session.get("authenticated"):
        # `bot_clientes_activo` se lee de la base y no de la sesión: el
        # interruptor se mueve desde admin y tiene que surtir efecto sin que
        # el franquiciatario vuelva a entrar.
        tenant = get_current_tenant() or {}
        # Cuánta gente activa tiene la franquicia. El panel esconde la
        # columna de Staff cuando hay una sola: en una agencia de una
        # persona esa columna repite el mismo nombre en cada renglón. Se
        # deduce y no se configura — el día que den de alta a la segunda
        # persona aparece sola, sin que nadie tenga que acordarse de un
        # interruptor.
        try:
            activos = sum(1 for v in listar_vendedores(tenant.get("id"))
                          if v.get("activo"))
        except Exception:
            activos = 1
        return jsonify({
            "authenticated": True,
            "tenant_id": session.get("tenant_id"),
            "tenant_name": session.get("tenant_name", ""),
            "is_admin": session.get("is_admin", False),
            "bot_clientes_activo": bool(tenant.get("bot_clientes_activo")),
            "staff_activos": activos,
        })
    return jsonify({"authenticated": False}), 401


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ═══════════════════════════════════
# AGENT PANEL ROUTES
# ═══════════════════════════════════

@app.route("/agent")
@require_auth
def agent_panel():
    return render_template("agent.html")


@app.route("/errors")
@require_auth
def errors_panel():
    return render_template("errors.html")


@app.route("/monitor")
@require_auth
def monitor_panel():
    return render_template("monitor.html")


@app.route("/history")
@require_auth
def history_panel():
    return render_template("history.html")


@app.route("/metrics")
@require_auth
def metrics_page():
    return render_template("metrics.html")


@app.route("/transcript/<session_id>")
@require_auth
def transcript_page(session_id):
    verify_tenant_access(session_id)
    return render_template("transcript.html")


# ═══════════════════════════════════
# CONVERSATION QUALITY ANALYSIS
# ═══════════════════════════════════

def analyze_conversation_quality(history):
    """Detect quality issues in a conversation using heuristics."""
    flags = []
    if not history:
        return flags

    user_msgs = [m for m in history if m["role"] == "user"]
    bot_msgs = [m for m in history if m["role"] == "assistant" and not m.get("content", "").startswith("[SISTEMA") and not m.get("content", "").startswith("[AGENTE")]

    frustration_words = [
        "no entiendes", "no me entiendes", "ya te dije", "otra vez",
        "no es lo que", "no eso no", "te estoy diciendo", "no funciona",
        "eso ya lo dije", "repito", "no sirve", "no me ayudas",
        "mal", "error", "incorrecto", "equivocado",
    ]
    for msg in user_msgs:
        content_lower = msg.get("content", "").lower()
        for keyword in frustration_words:
            if keyword in content_lower:
                flags.append({"type": "frustration", "label": "Cliente frustrado", "detail": f'"{keyword}" detectado'})
                break
        if flags and flags[-1]["type"] == "frustration":
            break

    if len(user_msgs) >= 3:
        for i in range(1, len(user_msgs)):
            prev = user_msgs[i-1].get("content", "").lower().strip()
            curr = user_msgs[i].get("content", "").lower().strip()
            if len(prev) > 10 and len(curr) > 10:
                prev_words = set(prev.split())
                curr_words = set(curr.split())
                if prev_words and curr_words:
                    overlap = len(prev_words & curr_words) / max(len(prev_words), len(curr_words))
                    if overlap > 0.6:
                        flags.append({"type": "repeated", "label": "Mensaje repetido", "detail": "El cliente repitio algo similar"})
                        break

    if len(bot_msgs) >= 2:
        for i in range(1, len(bot_msgs)):
            prev = bot_msgs[i-1].get("content", "").lower().strip()
            curr = bot_msgs[i].get("content", "").lower().strip()
            if len(prev) > 20 and len(curr) > 20:
                prev_words = set(prev.split())
                curr_words = set(curr.split())
                if prev_words and curr_words:
                    overlap = len(prev_words & curr_words) / max(len(prev_words), len(curr_words))
                    if overlap > 0.7:
                        flags.append({"type": "looping", "label": "IA repitiendo", "detail": "Respuestas muy similares detectadas"})
                        break

    user_count = len(user_msgs)
    if user_count > 12:
        flags.append({"type": "long", "label": "Conversacion larga", "detail": f"{user_count} mensajes del cliente sin cotizacion"})
    elif user_count > 8:
        flags.append({"type": "long_warning", "label": "Conversacion extensa", "detail": f"{user_count} mensajes del cliente"})

    return flags


# ═══════════════════════════════════
# API ENDPOINTS (scoped by tenant)
# ═══════════════════════════════════

@app.route("/api/provider-health", methods=["GET"])
@require_auth
def provider_health():
    """Reports per-provider success rate over the last 24h of searches.

    Looks at all recent conversations with supplier_stats and computes
    how many results each provider returned. Agents can use this to
    spot when a provider has been failing repeatedly.
    """
    from datetime import timezone
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    counts = {}  # provider -> {"total": N, "success": N, "results": N}
    tenant_id = get_tenant_id()
    for sid, convo in load_all_conversations(tenant_id=tenant_id).items():
        stats = convo.get("supplier_stats") or {}
        providers = stats.get("providers_searched") or []
        searched_at = convo.get("supplier_searched_at")
        if not searched_at or not providers:
            continue
        try:
            ts = datetime.fromisoformat(searched_at)
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts < cutoff:
                continue
        except Exception:
            continue
        # Count results per provider from supplier_raw
        raw = convo.get("supplier_raw") or {}
        by_sup = {}
        for r in raw.get("results", []):
            s = (r.get("supplier") or "").lower().replace(" ", "")
            by_sup[s] = by_sup.get(s, 0) + 1
        for p in providers:
            c = counts.setdefault(p, {"total": 0, "success": 0, "results": 0})
            c["total"] += 1
            got = by_sup.get(p.lower().replace(" ", ""), 0) + by_sup.get("travelinn" if p == "travelinn" else p.lower(), 0)
            got = max(got, by_sup.get(p.lower(), 0))
            if got > 0:
                c["success"] += 1
                c["results"] += got

    report = []
    for p, c in counts.items():
        rate = (c["success"] / c["total"] * 100) if c["total"] else 0
        status = "healthy" if rate >= 70 else "degraded" if rate >= 30 else "failing"
        report.append({
            "provider": p,
            "searches_24h": c["total"],
            "successes_24h": c["success"],
            "success_rate_pct": round(rate, 1),
            "total_results_24h": c["results"],
            "status": status,
        })
    report.sort(key=lambda x: x["success_rate_pct"])
    return jsonify({"providers": report, "window_hours": 24})


@app.route("/api/pending-quotes", methods=["GET"])
@require_auth
def pending_quotes():
    tenant_id = get_tenant_id()
    pending = []
    for sid, convo in load_all_conversations(tenant_id=tenant_id).items():
        if convo.get("quote_ready") and not convo.get("prices_submitted"):
            convo = _heal_stale_searching(convo, sid, tenant_id=tenant_id)
            raw_sr = convo.get("supplier_results")
            # supplier_results can be a list (AI-ranked) or dict (legacy)
            if isinstance(raw_sr, list):
                sr_list = raw_sr
                sr_source = "multi"
            elif isinstance(raw_sr, dict):
                sr_list = raw_sr.get("results", [])
                sr_source = raw_sr.get("source")
            else:
                sr_list = []
                sr_source = None
            stats = convo.get("supplier_stats") or {}
            # Debug/QA: expose raw per-provider results so the agent portal
            # can render a "what the scraper actually returned" panel for
            # spot-checking AI ranking decisions. Safe to drop once we trust
            # the pipeline.
            raw_debug = convo.get("supplier_raw") or {}
            pending.append({
                "session_id": sid,
                "quote_request": convo["quote_request"],
                "lead_status": convo.get("lead_status", "nuevo"),
                "supplier_status": convo.get("supplier_status"),
                "supplier_results": sr_list,
                "supplier_source": sr_source,
                "supplier_searched_at": convo.get("supplier_searched_at"),
                "supplier_stats": stats,
                "supplier_raw": raw_debug,
            })
    return jsonify(pending)


@app.route("/api/needs-attention", methods=["GET"])
@require_auth
def needs_attention():
    tenant_id = get_tenant_id()
    attention = []
    for sid, convo in load_all_conversations(tenant_id=tenant_id).items():
        if convo.get("archived"):
            continue
        if convo.get("needs_human") and not convo.get("human_handled"):
            quote_req = convo.get("quote_request") or {}
            last_msg = ""
            for m in reversed(convo.get("history", [])):
                if m["role"] == "user":
                    last_msg = m["content"][:100]
                    break
            attention.append({
                "session_id": sid,
                "client_name": quote_req.get("nombre_cliente", "Cliente"),
                "reason": convo.get("human_reason", ""),
                "last_message": last_msg,
                "channel": "WhatsApp" if sid.startswith("wa_") else "Web",
            })
    return jsonify(attention)


@app.route("/api/submit-prices", methods=["POST"])
@require_auth
def submit_prices():
    data = request.json
    session_id = data.get("session_id")
    verify_tenant_access(session_id)
    prices = data.get("prices", [])

    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Conversation not found"}), 404

    convo["prices_submitted"] = True
    convo["prices"] = prices
    convo["lead_status"] = "cotizado"

    current_tenant = get_current_tenant()
    # Split quotation into messages (header, one per option, footer) so
    # the client gets digestible chunks instead of a wall of text. The
    # concatenated form is still stored in convo["quotation"] for
    # display in the agent panel.
    quotation_parts = agent.generate_quotation_parts(convo, prices, tenant_name=(current_tenant or {}).get("name"))
    quotation = "\n\n".join(quotation_parts)
    convo["quotation"] = quotation

    # Append each quotation part as its own visible assistant message so
    # the agent sees on the transcript exactly what the client received.
    # Previously this was bundled into one big [SISTEMA:] note, which the
    # UI filters out — the agent couldn't see the quote they just sent.
    now_iso = datetime.now().isoformat()
    for part in quotation_parts:
        if part.strip():
            convo["history"].append({
                "role": "assistant",
                "content": part,
                "ts": now_iso,
            })
    # Separate SISTEMA note for Claude so it doesn't re-emit a new JSON.
    # Hidden from the UI by the existing [SISTEMA prefix filter.
    convo["history"].append({
        "role": "assistant",
        "content": "[SISTEMA: La cotización YA fue entregada al cliente. NUNCA vuelvas a generar ###QUOTE_REQUEST### para este mismo viaje. Si el cliente dice que le gusta, le interesa o quiere reservar: '¡Excelente elección! Te comunico con uno de nuestros agentes para finalizar tu reservación. Te contactará en breve.' Si pide cambios: 'Entendido, le pido a nuestro equipo que busque más opciones. Te avisamos pronto.' NUNCA vuelvas a generar JSON para este viaje.]",
        "ts": now_iso,
    })

    # Send quotation via WhatsApp if this is a WhatsApp conversation.
    # Each part is its own message — header first, then one per option,
    # then footer. Pause ~1.5s between sends so WhatsApp doesn't reorder
    # messages delivered in the same second (observed: Opción 1 and 2
    # landing before the header).
    import time as _t
    wa_number = convo.get("whatsapp_number")
    if wa_number:
        for idx, part in enumerate(quotation_parts):
            if not part.strip():
                continue
            send_whatsapp_message(wa_number, part, current_tenant)
            if idx < len(quotation_parts) - 1:
                _t.sleep(1.5)
        base_url = request.host_url.rstrip("/")
        for att in convo.get("attachments", []):
            att_url = f"{base_url}/api/download/{att['saved_name']}"
            send_whatsapp_message(wa_number, f"📎 {att['original_name']}:\n{att_url}", current_tenant)
        convo["wa_quotation_sent"] = True

    save_conversation(session_id, convo)
    return jsonify({"quotation": quotation})


@app.route("/api/update-status", methods=["POST"])
@require_auth
def update_status():
    data = request.json
    session_id = data.get("session_id")
    verify_tenant_access(session_id)
    status = data.get("status")
    if status not in ("nuevo", "cotizado", "reservado", "perdido"):
        return jsonify({"error": "Invalid status"}), 400
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Conversation not found"}), 404
    convo["lead_status"] = status
    save_conversation(session_id, convo)
    return jsonify({"success": True})


@app.route("/api/delete-data", methods=["POST"])
@require_auth
def delete_data():
    data = request.json
    session_id = data.get("session_id")
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Conversation not found"}), 404
    wa_number = convo.get("whatsapp_number")
    if wa_number:
        tenant = get_current_tenant()
        send_whatsapp_message(wa_number, "Tus datos han sido eliminados de nuestro sistema. Si necesitas algo en el futuro, no dudes en contactarnos.", tenant)
    delete_conversation(session_id)
    return jsonify({"success": True})


@app.route("/api/transcript/<session_id>", methods=["GET"])
@require_auth
def get_transcript(session_id):
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    if convo.get("needs_human") and not convo.get("human_handled"):
        convo["human_handled"] = True
        save_conversation(session_id, convo)
    quote_req = convo.get("quote_request") or {}
    # Surface prior search snapshots (up to 10) so the transcript UI
    # can offer time-travel. The full snapshot payload is large, so we
    # only ship a thin summary here and serve the full snapshot via
    # /api/transcript/<sid>/search-history/<idx> on demand.
    search_history_summary = []
    for idx, snap in enumerate(convo.get("search_history") or []):
        stats = snap.get("supplier_stats") or {}
        results = snap.get("supplier_results") or []
        search_history_summary.append({
            "idx": idx,
            "ts": snap.get("ts"),
            "destino": (snap.get("quote_request") or {}).get("destino", ""),
            "fecha_ida": (snap.get("quote_request") or {}).get("fecha_ida", ""),
            "fecha_vuelta": (snap.get("quote_request") or {}).get("fecha_vuelta", ""),
            "total_ranked": stats.get("total_ranked") or len(results),
            "total_raw": stats.get("total_raw"),
            "search_time_seconds": stats.get("search_time_seconds"),
            "providers_searched": stats.get("providers_searched") or [],
            "cheapest_total": min((r.get("price_total") or 10**9 for r in results), default=None) if results else None,
        })

    return jsonify({
        "session_id": session_id,
        "lead_status": convo.get("lead_status", "nuevo"),
        "client_name": quote_req.get("nombre_cliente", "Cliente"),
        "destino": quote_req.get("destino", ""),
        "whatsapp_number": convo.get("whatsapp_number", ""),
        "channel": "WhatsApp" if session_id.startswith("wa_") else "Web",
        "messages": [{"role": m["role"], "content": m["content"], "ts": m.get("ts")} for m in convo.get("history", [])],
        "search_history": search_history_summary,
    })


@app.route("/api/transcript/<session_id>/search-history/<int:idx>", methods=["GET"])
@require_auth
def get_search_snapshot(session_id, idx):
    """Full snapshot payload for a specific entry in the conversation's
    search_history. Indices match /api/transcript's `search_history[].idx`.
    """
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    history = convo.get("search_history") or []
    if idx < 0 or idx >= len(history):
        return jsonify({"error": "Index out of range"}), 404
    snap = history[idx]
    return jsonify({
        "session_id": session_id,
        "idx": idx,
        "ts": snap.get("ts"),
        "quote_request": snap.get("quote_request") or {},
        "supplier_raw": snap.get("supplier_raw") or {},
        "supplier_results": snap.get("supplier_results") or [],
        "supplier_stats": snap.get("supplier_stats") or {},
    })


@app.route("/api/conversations/<session_id>/archive", methods=["POST"])
@require_auth
def archive_conversation(session_id):
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    convo["archived"] = True
    convo["archived_at"] = datetime.now().isoformat()
    save_conversation(session_id, convo, tenant_id=get_tenant_id())
    return jsonify({"success": True})


@app.route("/api/conversations/<session_id>/unarchive", methods=["POST"])
@require_auth
def unarchive_conversation(session_id):
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    convo["archived"] = False
    convo.pop("archived_at", None)
    save_conversation(session_id, convo, tenant_id=get_tenant_id())
    return jsonify({"success": True})


# ── Supplier auto-search endpoints (browser-agent integration) ──

@app.route("/api/supplier-results/<session_id>", methods=["GET"])
@require_auth
def get_supplier_results(session_id):
    """Returns auto-fetched supplier results for a quote (or status)."""
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    # Heal any stale "searching" left over from a crashed worker.
    convo = _heal_stale_searching(convo, session_id)
    raw_sr = convo.get("supplier_results")
    if isinstance(raw_sr, list):
        sr_payload = {"results": raw_sr, "source": "multi", "errors": []}
    elif isinstance(raw_sr, dict):
        sr_payload = raw_sr
    else:
        sr_payload = {"results": [], "errors": [], "source": "none"}
    # Debug/QA payload — raw per-provider results before dedup + AI ranking.
    # Frontend shows this in a collapsible debug panel so we can verify the
    # scraper coverage and AI pruning while building trust in the pipeline.
    # Remove this `raw` key (and the corresponding UI block) once ranking is trusted.
    raw_debug = convo.get("supplier_raw") or {}
    return jsonify({
        "status": convo.get("supplier_status", "none"),
        "results": sr_payload,
        "searched_at": convo.get("supplier_searched_at"),
        "stats": convo.get("supplier_stats"),
        "raw": raw_debug,
    })


@app.route("/api/conversations/<session_id>", methods=["DELETE"])
@require_admin
def delete_conversation_endpoint(session_id):
    """Delete a conversation — admin-only because this wipes the bot's
    memory permanently. Non-admin agents can still archive via the
    separate /archive endpoint, which hides from the dashboard
    without destroying history."""
    verify_tenant_access(session_id)
    from db import delete_conversation
    delete_conversation(session_id)
    return jsonify({"ok": True, "deleted": session_id})


@app.route("/api/stop-search/<session_id>", methods=["POST"])
@require_auth
def stop_supplier_search(session_id):
    """Agent-initiated cancel: flip supplier_status to 'done' so the UI
    unblocks. The background scraper thread can't truly be killed (Playwright's
    C-level network calls aren't interruptible), but any partial results it
    already persisted remain visible and it'll stop overwriting once the
    user accepts/submits a quote. For the agent's mental model: 'I don't
    want to wait anymore, let me proceed.'"""
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    if convo.get("supplier_status") == "searching":
        convo["supplier_status"] = "done"
        convo["supplier_cancelled_at"] = datetime.now().isoformat()
        save_conversation(session_id, convo, tenant_id=get_tenant_id())
    return jsonify({"status": "stopped"})


@app.route("/api/search-suppliers/<session_id>", methods=["POST"])
@require_auth
def trigger_supplier_search(session_id):
    """Manually trigger a supplier search for a quote (agent-initiated).
    Bypasses the per-tenant flag because the agent is making an explicit
    decision to run it."""
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    if not convo.get("quote_request"):
        return jsonify({"error": "No quote request"}), 400
    tenant = get_current_tenant() or {}
    import threading
    threading.Thread(
        target=_auto_search_suppliers,
        args=(session_id, convo["quote_request"], tenant.get("id")),
        daemon=True,
    ).start()
    return jsonify({"status": "searching"})


@app.route("/api/send-reply", methods=["POST"])
@require_auth
def send_reply():
    data = request.json
    session_id = data.get("session_id")
    verify_tenant_access(session_id)
    message = data.get("message", "").strip()
    if not message:
        return jsonify({"error": "Empty message"}), 400
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Conversation not found"}), 404

    import pytz
    mexico_tz = pytz.timezone("America/Mexico_City")

    convo["history"].append({
        "role": "assistant",
        "content": f"[AGENTE] {message}",
        "ts": datetime.now(mexico_tz).isoformat(),
    })

    if session_id.startswith("wa_") and convo.get("whatsapp_number"):
        try:
            tenant = get_current_tenant()
            send_whatsapp_message(convo["whatsapp_number"], message, tenant)
        except Exception as e:
            log_error(session_id, "send_reply_error", str(e), {"message": message}, tenant_id=get_tenant_id())
            save_conversation(session_id, convo)
            return jsonify({"error": "No se pudo enviar. La ventana de 24 horas puede haber expirado."}), 400

    save_conversation(session_id, convo)
    return jsonify({"success": True})


@app.route("/api/monitor", methods=["GET"])
@require_auth
def get_monitor():
    tenant_id = get_tenant_id()
    # include_archived=true means "show the archived view" (only archived).
    # Default (false) means the active view (only unarchived). The two
    # views are mutually exclusive, like Gmail's Inbox vs Trash.
    archived_only = request.args.get("include_archived") in ("1", "true", "yes")
    conversations = []
    for sid, convo in load_all_conversations(tenant_id=tenant_id).items():
        if bool(convo.get("archived")) != archived_only:
            continue
        history = convo.get("history", [])
        quote_req = convo.get("quote_request") or {}
        visible_msgs = [m for m in history if not m.get("content", "").startswith("[SISTEMA")]
        preview = visible_msgs[-4:] if len(visible_msgs) > 4 else visible_msgs
        flags = analyze_conversation_quality(history)
        if convo.get("has_error"):
            flags.insert(0, {"type": "error", "label": "Error", "detail": convo.get("last_error", "")[:80]})
        if convo.get("needs_human") and not convo.get("human_handled"):
            flags.insert(0, {"type": "human", "label": "Pide agente", "detail": convo.get("human_reason", "")})
        if convo.get("prices_submitted"):
            stage = "cotizado"
        elif convo.get("quote_ready"):
            stage = "esperando_precios"
        elif convo.get("needs_human"):
            stage = "necesita_agente"
        else:
            stage = "en_curso"
        first_ts = history[0].get("ts", "") if history else ""
        last_ts = history[-1].get("ts", "") if history else ""
        conversations.append({
            "session_id": sid,
            "client_name": quote_req.get("nombre_cliente", ""),
            "destino": quote_req.get("destino", ""),
            "channel": "WhatsApp" if sid.startswith("wa_") else "Web",
            "stage": stage,
            "lead_status": convo.get("lead_status", "nuevo"),
            "msg_count": len(history),
            "user_msg_count": len([m for m in history if m["role"] == "user"]),
            "first_ts": first_ts,
            "last_ts": last_ts,
            "flags": flags,
            "preview": [{"role": m["role"], "content": m["content"][:200], "ts": m.get("ts")} for m in preview],
            "archived": bool(convo.get("archived")),
            "quote_requested_at": convo.get("quote_requested_at", ""),
            "quote_request": quote_req,
        })
    conversations.sort(key=lambda c: (
        -len(c["flags"]),
        -(1 if any(f["type"] in ("error", "frustration", "human") for f in c["flags"]) else 0),
    ))
    return jsonify(conversations)


@app.route("/api/errors", methods=["GET"])
@require_auth
def get_errors():
    tenant_id = get_tenant_id()
    errors = load_errors(50, tenant_id=tenant_id)
    stuck = []
    for sid, convo in load_all_conversations(tenant_id=tenant_id).items():
        needs_attention = False
        reason = ""
        if convo.get("has_error"):
            needs_attention = True
            reason = "Error: " + convo.get("last_error", "Unknown")
        elif convo.get("quote_ready") and not convo.get("prices_submitted"):
            requested_at = convo.get("quote_requested_at", "")
            if requested_at:
                try:
                    req_time = datetime.fromisoformat(requested_at)
                    if (datetime.now() - req_time).total_seconds() > 86400:
                        needs_attention = True
                        reason = "Cotizacion pendiente hace mas de 24h"
                except (ValueError, TypeError):
                    pass
        if needs_attention:
            quote_req = convo.get("quote_request") or {}
            stuck.append({
                "session_id": sid,
                "client_name": quote_req.get("nombre_cliente", "Desconocido"),
                "channel": "WhatsApp" if sid.startswith("wa_") else "Web",
                "reason": reason,
                "history_length": len(convo.get("history", [])),
                "last_message": convo.get("history", [{}])[-1].get("content", "")[:100] if convo.get("history") else "",
            })
    return jsonify({"errors": errors, "stuck": stuck})


@app.route("/api/errors", methods=["DELETE"])
@require_auth
def clear_errors_endpoint():
    tenant_id = get_tenant_id()
    removed = clear_errors(tenant_id=tenant_id)
    return jsonify({"success": True, "removed": removed})


@app.route("/api/quote-history", methods=["GET"])
@require_auth
def quote_history():
    tenant_id = get_tenant_id()
    completed = []
    for sid, convo in load_all_conversations(tenant_id=tenant_id).items():
        if convo.get("prices_submitted") and convo.get("quotation"):
            quote_req = convo.get("quote_request") or {}
            completed.append({
                "session_id": sid,
                "client_name": quote_req.get("nombre_cliente", "Cliente"),
                "destino": quote_req.get("destino", ""),
                "fecha_ida": quote_req.get("fecha_ida", ""),
                "fecha_vuelta": quote_req.get("fecha_vuelta", ""),
                "adultos": quote_req.get("adultos", 0),
                "ninos": quote_req.get("ninos", 0),
                "tipo": quote_req.get("tipo", ""),
                "categoria": quote_req.get("categoria_hotel", ""),
                "prices": convo.get("prices", []),
                "channel": "WhatsApp" if sid.startswith("wa_") else "Web",
                "quote_requested_at": convo.get("quote_requested_at", ""),
                "lead_status": convo.get("lead_status", "cotizado"),
            })
    completed.sort(key=lambda x: x.get("quote_requested_at", ""), reverse=True)
    return jsonify(completed)


@app.route("/api/metrics", methods=["GET"])
@require_auth
def get_metrics():
    tenant_id = get_tenant_id()
    convos = load_all_conversations(tenant_id=tenant_id)
    total = len(convos)
    by_status = {"nuevo": 0, "cotizado": 0, "reservado": 0, "perdido": 0}
    quotes_sent = 0
    destinations = {}
    quotes_by_date = {}
    for sid, convo in convos.items():
        status = convo.get("lead_status", "nuevo")
        by_status[status] = by_status.get(status, 0) + 1
        if convo.get("prices_submitted"):
            quotes_sent += 1
        dest = (convo.get("quote_request") or {}).get("destino", "")
        if dest:
            destinations[dest] = destinations.get(dest, 0) + 1
        req_at = convo.get("quote_requested_at", "")
        if req_at:
            date_key = req_at[:10]
            quotes_by_date[date_key] = quotes_by_date.get(date_key, 0) + 1
    top_destinations = sorted(destinations.items(), key=lambda x: -x[1])[:10]
    conversion = round(by_status["reservado"] / total * 100, 1) if total > 0 else 0
    daily = sorted(quotes_by_date.items())[-30:]
    return jsonify({
        "total": total,
        "by_status": by_status,
        "quotes_sent": quotes_sent,
        "conversion_rate": conversion,
        "top_destinations": [{"destino": d, "count": c} for d, c in top_destinations],
        "daily": [{"date": d, "count": c} for d, c in daily],
    })


# ═══════════════════════════════════
# CHAT (web widget — public)
# ═══════════════════════════════════

@app.route("/api/chat", methods=["POST"])
def chat():
    data = request.json
    session_id = data.get("session_id", "default")
    message = data.get("message", "")
    tenant_slug = data.get("tenant", "admin")

    tenant = get_tenant_by_slug(tenant_slug)
    tenant_id = tenant["id"] if tenant else None

    # El mismo interruptor que en WhatsApp: es el mismo bot atendiendo al
    # mismo cliente, solo que por la web. Apagarlo en un lado y dejarlo
    # abierto en el otro sería apagarlo a medias.
    if tenant and not tenant.get("bot_clientes_activo"):
        return jsonify({"error": "chat_desactivado"}), 403

    convo = load_conversation(session_id)
    if convo is None:
        convo = agent.new_conversation()

    was_quote_ready = convo.get("quote_ready", False)
    prev_replaced_at = convo.get("quote_replaced_at")
    response = agent.respond(convo, message, tenant_name=(tenant or {}).get("name"))
    save_conversation(session_id, convo, tenant_id=tenant_id)

    # Notify tenant when new quote is ready (web chat), OR when the bot
    # swapped in a fresh trip replacing a previously-quoted one.
    quote_replaced = convo.get("quote_replaced_at") and convo.get("quote_replaced_at") != prev_replaced_at
    if convo.get("quote_ready") and (not was_quote_ready or quote_replaced) and tenant:
        quote_req = convo.get("quote_request") or {}
        client = quote_req.get("nombre_cliente", "Cliente")
        dest = quote_req.get("destino", "")
        prefix = "Nueva solicitud de cotizacion" if not quote_replaced else "Segunda solicitud (mismo cliente)"
        notify_agents(f"{prefix} (Web):\n*{client}* - {dest}\n\nRevisa el panel de agente.", tenant)
        # Auto-search suppliers if the tenant has the flag enabled.
        _maybe_kick_supplier_search(tenant, session_id, quote_req)

    return jsonify({
        "response": response,
        "quote_ready": convo.get("quote_ready", False),
        "quote_request": convo.get("quote_request", None),
    })


# ═══════════════════════════════════
# WHATSAPP WEBHOOK (resolves tenant from To number)
# ═══════════════════════════════════

def _responder_vendedor(tenant, numero, respuesta, mensaje=""):
    """Manda la respuesta al usuario, con botones cuando se puede.

    El texto plano no es un plan B triste: es lo que se manda siempre que la
    respuesta no traiga botones, y también cuando el resumen no cabe en el
    límite de la plataforma o Twilio falla. La conversación funciona igual en
    los dos casos; los botones solo le quitan ambigüedad.
    """
    from crm import botones
    from crm.whatsapp_flow import Respuesta

    if isinstance(respuesta, str):
        respuesta = Respuesta(respuesta)

    # Lo que el bot acaba de decir es el contexto del siguiente mensaje del
    # usuario. Sin esto el turno lee "15,988 USD" a secas y no puede saber
    # que es la respuesta a "dime cuál es el valor correcto".
    #
    # Aquí, y en ningún otro lado. Es el único punto por el que sale TODO lo
    # que el usuario lee, así que es el único que puede guardar la
    # conversación completa. Cuando esto escribía en la venta pendiente, un
    # mensaje sin venta abierta no dejaba rastro; y cuando además la rama de
    # consultas escribía por su cuenta, había dos memorias que podían
    # contradecirse. Una sola memoria necesita un solo escritor.
    try:
        import db as _db
        quien = _db.get_vendedor_por_whatsapp(tenant["id"], numero)
        if quien:
            _db.recordar_conversacion(quien["id"], tenant["id"],
                                      mensaje, respuesta.texto)
    except Exception as e:
        print(f"CRM memoria error: {e}", flush=True)

    # Antes de intentar mandarla, no después: los botones tienen su propio
    # `return` cuando sí se pudieron mandar, y esa salida temprana se
    # brincaba esta línea. El turno que llevó a Edgar a proponer una venta
    # nueva del itinerario de Javier no dejó rastro de su respuesta en la
    # traza por exactamente esto — la tarjeta de confirmación va con
    # botones.
    from crm import traza as _traza
    _traza.paso("respuesta", texto=respuesta.texto[:600],
                con_botones=bool(respuesta.plantilla))
    try:
        if botones.enviar(tenant, numero, respuesta):
            return
    except Exception as e:
        print(f"CRM botones error: {e}", flush=True)
    try:
        send_whatsapp_message(numero, respuesta.texto, tenant,
                              media_url=respuesta.adjunto or None)
    except Exception as e:
        print(f"CRM WhatsApp send error: {e}", flush=True)


# Cuánto se espera antes de procesar lo que mandó un usuario, para que las
# piezas de una misma venta lleguen juntas al modelo. Los archivos viajan en
# tanda —dos vouchers seguidos— así que ahí se espera más; un texto suelto
# casi siempre es una respuesta y no debe hacer esperar a nadie.
VENTANA_ARCHIVOS = int(os.getenv("CRM_VENTANA_ARCHIVOS_SEG", "12"))
VENTANA_TEXTO = int(os.getenv("CRM_VENTANA_TEXTO_SEG", "4"))


def _procesar_mensaje_vendedor(tenant, vendedor, from_number, body, media=None,
                               boton=""):
    """Registro de ventas conversado, juntando lo que llega en ráfaga.

    El usuario rara vez manda una sola cosa: llegan el voucher del vuelo y
    el del hotel con dos segundos de diferencia, o la conversación y luego la
    liga. Si cada mensaje se procesa por su lado, el modelo nunca ve las
    piezas juntas y acaban siendo ventas distintas — pasó de verdad.

    Por eso el mensaje se encola, se espera un momento a que caiga el resto,
    y se procesa todo junto. La cola vive en la base porque el backend corre
    con varios procesos de gunicorn y dos mensajes seguidos pueden caer en
    procesos distintos. El reclamo es atómico: si tres procesos despiertan a
    la vez, solo uno se lleva el lote.
    """
    # Todo lo que llame al modelo de aquí en adelante se le carga a este
    # vendedor. Se abre una sola vez y no hace falta pasarlo por parámetro a
    # las nueve funciones que hablan con la API. Ver crm/gasto.py.
    from crm import traza
    with traza.abrir(tenant["id"], vendedor["id"],
                     mensaje=(f"[botón:{boton}] " if boton else "") + (body or "")):
        if media:
            traza.paso("adjuntos", cuantos=len(media))
        _atender_mensaje_vendedor(tenant, vendedor, from_number, body, media,
                                  boton)


def _atender_mensaje_vendedor(tenant, vendedor, from_number, body, media,
                              boton):
    """El trabajo de verdad. `_procesar_mensaje_vendedor` solo abre el
    contexto de gasto y llama aquí."""
    import time
    import db as _db
    from crm.whatsapp_flow import manejar_lote, manejar_mensaje, trae_liga
    from crm.media import MediaNoSoportado, _descargar, es_pdf, es_imagen
    from crm import almacen

    tenant_id = tenant["id"]

    # La primera vez que este usuario escribe, se le explica cómo funciona
    # —una sola vez— y se le da la liga de subida de una. Va antes de
    # procesar su mensaje, no en lugar de él: lo que mandó se atiende igual.
    if marcar_bienvenida(vendedor["id"], tenant_id):
        from crm.whatsapp_flow import bienvenida
        try:
            send_whatsapp_message(
                from_number,
                bienvenida(tenant, vendedor, tenant_id, vendedor["id"]),
                tenant)
        except Exception as e:
            print(f"CRM bienvenida error: {e}", flush=True)
        # Si el primer mensaje era un saludo, la bienvenida YA lo contestó.
        # Seguir adelante le mandaba dos mensajes seguidos, el segundo
        # preguntándole qué necesitaba justo después de habérselo explicado.
        # Con material de verdad —un archivo, una venta dictada— sí se sigue.
        if not media and len((body or "").strip()) < 25:
            return

    # Un botón es una respuesta a algo que ya está en pantalla: no tiene nada
    # que esperar y hacerlo sentiría lentísimo.
    if boton:
        try:
            respuesta = manejar_mensaje(tenant, vendedor, body, db=_db, boton=boton)
        except Exception as e:
            print(f"CRM WhatsApp error: {e}", flush=True)
            log_error(None, "crm_whatsapp", str(e), tenant_id=tenant_id)
            respuesta = ("Algo falló de mi lado al procesar eso. Intenta de "
                         "nuevo en un momento.")
        _responder_vendedor(tenant, from_number, respuesta, mensaje=boton)
        return

    ruta = nombre = tipo = None
    if media and media.get("url"):
        try:
            datos = _descargar(media["url"], tenant)
            nombre = media.get("filename") or "documento"
            tipo = media.get("content_type", "")
            if not (es_pdf(tipo, datos) or es_imagen(tipo, datos)
                    or datos[:2] == b"PK" or b"\x00" not in datos[:1024]):
                raise MediaNoSoportado(
                    "No sé leer ese tipo de archivo. Mándame un PDF, una "
                    "captura, o cuéntame los datos.")
            ruta = almacen.guardar(tenant_id, nombre, datos)
        except MediaNoSoportado as e:
            _responder_vendedor(tenant, from_number, str(e),
                                mensaje=f"[archivo] {nombre or ''}")
            return
        except Exception as e:
            print(f"CRM media error: {e}", flush=True)
            log_error(None, "crm_media", str(e), tenant_id=tenant_id)
            _responder_vendedor(
                tenant, from_number,
                "No pude abrir ese archivo. Si es una conversación exportada, "
                "pídeme la liga para subirla.",
                mensaje=f"[archivo] {nombre or ''}")
            return

    _db.encolar_mensaje(tenant_id, vendedor["id"], texto=body or "",
                        archivo_path=ruta, archivo_nombre=nombre,
                        content_type=tipo)

    # Cuánto esperar. Los archivos llegan en tanda, así que ahí se espera
    # más. Un texto suelto contestando a un resumen no debería esperar nada,
    # pero sí un respiro por si viene acompañado.
    espera = VENTANA_ARCHIVOS if ruta else VENTANA_TEXTO
    time.sleep(espera)

    lote = _db.reclamar_lote(tenant_id, vendedor["id"])
    if not lote:
        # Otro proceso se llevó el lote, incluido este mensaje. Él contesta.
        return

    dicho = " ".join(m.get("texto") or "" for m in lote).strip()
    if trae_liga(dicho):
        try:
            send_whatsapp_message(
                from_number, "Voy abriendo la liga, dame unos segundos…", tenant)
        except Exception as e:
            print(f"CRM aviso error: {e}", flush=True)

    try:
        respuesta = manejar_lote(tenant, vendedor, lote, db=_db)
    except Exception as e:
        print(f"CRM WhatsApp error: {e}", flush=True)
        log_error(None, "crm_whatsapp", str(e), tenant_id=tenant_id)
        respuesta = ("Algo falló de mi lado al procesar eso. Intenta de nuevo "
                     "en un momento.")
    _responder_vendedor(tenant, from_number, respuesta, mensaje=dicho)


def _process_whatsapp_message(from_number, to_number, body, media=None, boton=""):
    """Background processing for WhatsApp messages so the webhook returns
    immediately and Twilio doesn't retry on slow AI calls."""
    # Resolve tenant from the Twilio number that received the message
    tenant = get_tenant_by_twilio_phone(to_number)
    if not tenant:
        # Fallback: try normalizing the number format
        normalized = to_number.strip().replace(" ", "")
        if not normalized.startswith("whatsapp:+"):
            normalized = "whatsapp:+" + normalized.replace("whatsapp:", "").lstrip("+")
        tenant = get_tenant_by_twilio_phone(normalized)
    if not tenant:
        # Fallback: if only one tenant exists, use it (sandbox mode)
        from db import list_tenants
        all_tenants = list_tenants()
        if len(all_tenants) == 1:
            tenant = get_tenant(all_tenants[0]["id"])
            print(f"WhatsApp: fallback to single tenant for To={to_number}")
    if not tenant:
        print(f"WhatsApp: no tenant for To={to_number}")
        return

    tenant_id = tenant["id"]

    # El mismo número de la agencia recibe a dos personas muy distintas: sus
    # clientes, que piden cotización, y el propio franquiciatario, que le
    # reenvía conversaciones para registrar ventas. Se distinguen por el
    # número de origen: si está dado de alta como staff, va al CRM.
    vendedor = get_vendedor_por_whatsapp(tenant_id, from_number)
    if vendedor:
        _procesar_mensaje_vendedor(tenant, vendedor, from_number, body, media, boton)
        return

    # De aquí para abajo, quien escribe es un cliente. Ese bot se prende por
    # franquicia y viene apagado: el flujo de atención al cliente todavía no
    # está definido, y contestarle a medias al cliente de alguien más hace
    # más daño que no contestarle. Callado es la respuesta correcta mientras
    # tanto — el teléfono de la agencia lo sigue atendiendo una persona.
    if not tenant.get("bot_clientes_activo"):
        print(f"WhatsApp: bot de clientes apagado para tenant {tenant_id}, "
              f"mensaje ignorado", flush=True)
        return

    session_id = f"wa_{tenant_id}_{from_number.replace('whatsapp:', '').replace('+', '')}"

    convo = load_conversation(session_id)
    if convo is None:
        convo = agent.new_conversation()
        convo["whatsapp_number"] = from_number

    try:
        was_quote_ready = convo.get("quote_ready", False)
        was_needs_human = convo.get("needs_human", False)
        prev_replaced_at = convo.get("quote_replaced_at")

        print(f"WhatsApp: calling AI...", flush=True)
        response_text = agent.respond(convo, body, tenant_name=tenant.get("name"))
        print(f"WhatsApp: AI responded ({len(response_text)} chars)", flush=True)
        save_conversation(session_id, convo, tenant_id=tenant_id)
        print(f"WhatsApp: sending to {from_number}", flush=True)
        # Split on ###SPLIT### to send multiple separate messages
        parts = [p.strip() for p in response_text.split("###SPLIT###") if p.strip()]
        for part in parts:
            send_whatsapp_message(from_number, part, tenant)
            if len(parts) > 1:
                import time as _t; _t.sleep(1)
        print(f"WhatsApp: sent OK ({len(parts)} part{'s' if len(parts)>1 else ''})", flush=True)

        quote_replaced = convo.get("quote_replaced_at") and convo.get("quote_replaced_at") != prev_replaced_at
        if convo.get("quote_ready") and (not was_quote_ready or quote_replaced):
            quote_req = convo.get("quote_request") or {}
            client = quote_req.get("nombre_cliente", "Cliente")
            dest = quote_req.get("destino", "")
            prefix = "Nueva solicitud de cotizacion" if not quote_replaced else "Segunda solicitud (mismo cliente)"
            notify_agents(f"{prefix}:\n*{client}* - {dest}\n\nRevisa el panel de agente.", tenant)
            # Auto-search suppliers if the tenant has the flag enabled.
            _maybe_kick_supplier_search(tenant, session_id, quote_req)

        if convo.get("needs_human") and not was_needs_human:
            quote_req = convo.get("quote_request") or {}
            client = quote_req.get("nombre_cliente", "Cliente")
            reason = convo.get("human_reason", "")
            notify_agents(f"Atencion requerida:\n*{client}* - {reason}\n\nRevisa el panel de agente.", tenant)

        if convo.get("quotation") and not convo.get("wa_quotation_sent"):
            send_whatsapp_message(from_number, convo["quotation"], tenant)
            convo["wa_quotation_sent"] = True
            save_conversation(session_id, convo, tenant_id=tenant_id)

    except Exception as e:
        import traceback
        print(f"WhatsApp webhook error: {e}", flush=True)
        traceback.print_exc()
        log_error(session_id, "whatsapp_error", str(e), {
            "from": from_number, "body": body,
            "history_length": len(convo.get("history", [])),
        }, tenant_id=tenant_id)
        convo["has_error"] = True
        convo["last_error"] = str(e)
        save_conversation(session_id, convo, tenant_id=tenant_id)
        try:
            send_whatsapp_message(from_number, "Disculpa, tuve un problema tecnico. Tu informacion esta guardada y un agente te contactara pronto para ayudarte.", tenant)
        except Exception:
            pass


@app.route("/whatsapp", methods=["POST"])
def whatsapp_webhook():
    # Closed on purpose (security audit, 2026-10-23): this webhook never checked Twilio's signature, so anyone who knew the URL and a number could write as that person,
    # spend Anthropic tokens and make Twilio try to message that number. Nobody legitimate calls it: the number this bot served was disconnected on 2026-10-10, and the staff bot
    # (staff_bot_v2/webhook.py) has its own signed endpoint. 410 Gone, before anything in the request is read.
    abort(410)

    from_number = request.form.get("From", "").strip()
    to_number = request.form.get("To", "").strip()
    body = request.form.get("Body", "").strip()

    # Twilio no manda el archivo: manda una liga para descargarlo. Al exportar
    # una conversación WhatsApp produce un .txt (sin multimedia) o un .zip
    # (con), y la gente usa las dos sin fijarse. Ver crm/media.py.
    # Cuando el usuario toca un botón, Twilio manda su identificador. Es
    # una respuesta sin ambigüedad: no hay que interpretar nada.
    boton = (request.form.get("ButtonPayload") or "").strip()

    media = None
    try:
        if int(request.form.get("NumMedia", "0") or 0) > 0:
            tipo = request.form.get("MediaContentType0", "")
            # Twilio no manda el nombre original del archivo. Cuando alguien
            # comparte un documento, WhatsApp suele poner el nombre en el
            # cuerpo del mensaje; si no, se arma uno con la extensión del
            # tipo para que el usuario lo reconozca en la lista de la venta.
            nombre = (body or "").strip()
            if not nombre or len(nombre) > 120 or "\n" in nombre:
                ext = (tipo.split("/")[-1] or "bin").split(";")[0]
                nombre = f"documento.{ext}"
            media = {
                "url": request.form.get("MediaUrl0", ""),
                "content_type": tipo,
                "filename": nombre,
            }
    except ValueError:
        media = None

    # Normalize phone number formats
    if from_number and not from_number.startswith("whatsapp:+"):
        from_number = "whatsapp:+" + from_number.replace("whatsapp:", "").replace(" ", "").lstrip("+")
    print(f"WhatsApp: From={from_number} To={to_number} Body={body[:30]}", flush=True)

    if not body and not media and not boton:
        return str(MessagingResponse())

    # Hand off to a background thread so we ACK Twilio immediately (15s webhook
    # timeout). The reply is sent later via Twilio REST API in the worker.
    import threading
    threading.Thread(
        target=_process_whatsapp_message,
        args=(from_number, to_number, body, media, boton),
        daemon=True,
    ).start()

    return str(MessagingResponse())


@app.route("/api/health-check", methods=["GET"])
def health_check():
    """Scraper health check. Hit by an external cron (cron-job.org).
    Protected by a simple secret. Query params:
        secret=<HEALTH_CHECK_SECRET>        required
        provider=travelinn|hoteldo|xiinbal|all   default: all
        destino=<city>                      default: Cancun
    Runs the selected scraper(s) in a background thread and sends a
    WhatsApp alert via send_alert() on any failure."""
    secret = request.args.get("secret", "")
    expected = os.getenv("HEALTH_CHECK_SECRET", "voyage-health-2026")
    if secret != expected:
        return jsonify({"error": "unauthorized"}), 403

    # El cron de cron-job.org lleva semanas llamando esto a diario: los
    # scrapers fallan con cookies de mayo y la alerta de WhatsApp muere con
    # error 63016 (mensaje libre fuera de la ventana de 24h). Se responde sin
    # correr nada hasta que los scrapers se retomen.
    if not scrapers_enabled():
        return jsonify({
            "status": "disabled",
            "detail": "Scrapers en backlog. SCRAPERS_ENABLED=1 para reactivar.",
        }), 503

    provider = (request.args.get("provider") or "all").lower()
    if provider not in ("travelinn", "hoteldo", "xiinbal", "all"):
        provider = "all"
    destino = request.args.get("destino") or "Cancun"

    import threading

    def _run_check():
        try:
            # Single-provider legacy path still calls the TravelInn-only
            # script so its send_alert path and exit codes stay intact.
            if provider == "travelinn":
                from scripts.health_check import main
                main()
                return
            # Multi-provider path runs the unified runner in-process and
            # alerts via the same send_alert helper on any failure.
            import sys
            from scripts.health_check_all import _run_one, _build_quote
            from scripts.health_check import send_alert
            quote = _build_quote(destino)
            results = []
            if provider in ("travelinn", "all"):
                from browser_agent import search_travelinn
                results.append(_run_one("TravelInn", search_travelinn, quote, 3))
            if provider in ("hoteldo", "all"):
                from providers.hoteldo_scraper import search_hoteldo_scraper
                results.append(_run_one("HotelDO", search_hoteldo_scraper, quote, 3))
            if provider in ("xiinbal", "all"):
                from providers.xiinbal_scraper import search_xiinbal
                results.append(_run_one("Xiinbal", search_xiinbal, quote, 3))
            failed = [r for r in results if not r["ok"]]
            if failed:
                lines = [f"- {r['provider']}: {r['reason']}" for r in failed]
                send_alert(
                    f"⚠️ VOYAGE HEALTH CHECK\n\n"
                    f"Búsqueda: {quote['destino']} {quote['fecha_ida']} → {quote['fecha_vuelta']}\n"
                    f"Fallas:\n" + "\n".join(lines)
                )
        except Exception as e:
            print(f"[health_check] endpoint error: {e}", flush=True)

    threading.Thread(target=_run_check, daemon=True).start()
    return jsonify({"status": "running", "provider": provider, "destino": destino})


@app.route("/api/get-quotation/<session_id>", methods=["GET"])
@require_auth
def get_quotation(session_id):
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"ready": False, "followup_messages": []})
    followups = convo.pop("followup_messages", [])
    if followups:
        save_conversation(session_id, convo)
    if convo.get("quotation"):
        attachments = [
            {"name": att["original_name"], "url": f"/api/download/{att['saved_name']}"}
            for att in convo.get("attachments", [])
        ]
        return jsonify({"ready": True, "quotation": convo["quotation"], "followup_messages": followups, "attachments": attachments})
    return jsonify({"ready": False, "followup_messages": followups, "attachments": []})


# ═══════════════════════════════════
# FILE UPLOADS
# ═══════════════════════════════════

UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


@app.route("/api/upload-attachment/<session_id>", methods=["POST"])
@require_auth
def upload_attachment(session_id):
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Conversation not found"}), 404
    if "file" not in request.files:
        return jsonify({"error": "No file provided"}), 400
    file = request.files["file"]
    if file.filename == "":
        return jsonify({"error": "No file selected"}), 400
    import uuid
    ext = os.path.splitext(file.filename)[1]
    safe_name = f"{session_id}_{uuid.uuid4().hex[:8]}{ext}"
    filepath = os.path.join(UPLOAD_FOLDER, safe_name)
    file.save(filepath)
    if "attachments" not in convo:
        convo["attachments"] = []
    convo["attachments"].append({
        "original_name": file.filename,
        "saved_name": safe_name,
    })
    save_conversation(session_id, convo)
    return jsonify({"success": True, "filename": file.filename})


@app.route("/api/download/<filename>", methods=["GET"])
def download_attachment(filename):
    filepath = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.exists(filepath):
        return jsonify({"error": "File not found"}), 404
    original_name = filename
    for convo in load_all_conversations().values():
        for att in convo.get("attachments", []):
            if att["saved_name"] == filename:
                original_name = att["original_name"]
                break
    return send_file(filepath, as_attachment=True, download_name=original_name)


# ═══════════════════════════════════
# PDF GENERATION
# ═══════════════════════════════════

@app.route("/api/quotation-pdf/<session_id>", methods=["GET"])
@require_auth
def quotation_pdf(session_id):
    verify_tenant_access(session_id)
    convo = load_conversation(session_id)
    if convo is None:
        return jsonify({"error": "Not found"}), 404
    if not convo.get("quotation"):
        return jsonify({"error": "No quotation yet"}), 404

    from fpdf import FPDF
    from chat import TravelAgent

    quote = convo.get("quote_request") or {}
    prices = convo.get("prices", [])
    adultos = quote.get("adultos", 0)
    ninos = quote.get("ninos", 0)
    total_travelers = adultos + ninos

    pdf_tenant = get_current_tenant() or {}
    brand = (pdf_tenant.get("name") or "").strip() or "Agencia de Viajes"

    pdf = FPDF()
    pdf.add_page()
    pdf.set_auto_page_break(auto=True, margin=15)

    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(0, 15, brand.upper(), ln=True, align="C")
    pdf.ln(10)

    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "COTIZACION", ln=True)
    pdf.set_draw_color(0, 117, 84)
    pdf.set_line_width(0.5)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(5)

    pdf.set_font("Helvetica", "", 11)
    client_name = (quote.get("nombre_cliente", "Cliente") or "Cliente").strip().title()
    destino = (quote.get("destino", "") or "").strip().title()
    tipo = quote.get("tipo", "")
    fecha_ida = TravelAgent._format_date(quote.get("fecha_ida", ""))
    fecha_vuelta = TravelAgent._format_date(quote.get("fecha_vuelta", ""))

    info = [
        ("Cliente", client_name),
        ("Destino", destino),
        ("Fechas", f"{fecha_ida} al {fecha_vuelta}"),
        ("Viajeros", f"{adultos} adultos" + (f", {ninos} ninos" if ninos else "")),
        ("Tipo", tipo),
    ]
    if quote.get("preferencias") and quote["preferencias"].lower() not in ["ninguna", "no", "n/a", ""]:
        info.append(("Preferencias", quote["preferencias"]))

    for label, value in info:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(40, 7, f"{label}:", 0)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 7, str(value), ln=True)

    pdf.ln(8)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 8, "OPCIONES", ln=True)
    pdf.set_draw_color(0, 117, 84)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(5)

    for i, price in enumerate(prices, 1):
        total_price = TravelAgent._parse_price(price.get("price_per_person", ""))
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, f"Opcion {i}", ln=True)
        pdf.set_font("Helvetica", "", 10)
        hotel_name = (price.get("hotel", "N/A") or "N/A").strip().title()
        pdf.cell(50, 6, "Hotel:", 0)
        pdf.cell(0, 6, hotel_name, ln=True)
        if price.get("flight_airline"):
            airline = price["flight_airline"].strip().title()
            schedule = price.get("flight_schedule", "")
            pdf.cell(50, 6, "Vuelo:", 0)
            pdf.cell(0, 6, f"{airline}" + (f" ({schedule})" if schedule else ""), ln=True)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(50, 6, "Precio paquete:", 0)
        pdf.cell(0, 6, TravelAgent._format_price(total_price), ln=True)
        if price.get("notes"):
            pdf.set_font("Helvetica", "I", 9)
            pdf.cell(50, 6, "Notas:", 0)
            pdf.cell(0, 6, price["notes"], ln=True)
        pdf.ln(5)

    pdf.ln(10)
    pdf.set_draw_color(0, 117, 84)
    pdf.line(10, pdf.get_y(), 200, pdf.get_y())
    pdf.ln(5)
    pdf.set_font("Helvetica", "I", 9)
    pdf.cell(0, 5, "Precios sujetos a disponibilidad. Cotizacion valida por 48 horas.", ln=True, align="C")
    pdf.cell(0, 5, brand, ln=True, align="C")

    pdf_bytes = pdf.output()
    buffer = io.BytesIO(pdf_bytes)
    buffer.seek(0)
    filename = f"cotizacion_{client_name.replace(' ', '_')}_{destino.replace(' ', '_')}.pdf"
    return send_file(buffer, mimetype="application/pdf", as_attachment=True, download_name=filename)


# ═══════════════════════════════════
# ADMIN PANEL
# ═══════════════════════════════════

@app.route("/admin")
@require_auth
@require_admin
def admin_panel():
    return render_template("admin.html")


@app.route("/api/tenants", methods=["GET"])
@require_auth
@require_admin
def api_list_tenants():
    return jsonify(list_tenants())


@app.route("/api/tenants", methods=["POST"])
@require_auth
@require_admin
def api_create_tenant():
    data = request.json
    try:
        tid = create_tenant(
            slug=data["slug"],
            name=data["name"],
            email=data["email"],
            password=data["password"],
            twilio_account_sid=data.get("twilio_account_sid", ""),
            twilio_auth_token=data.get("twilio_auth_token", ""),
            twilio_phone=data.get("twilio_phone", ""),
            travelinn_user=data.get("travelinn_user", ""),
            travelinn_pass=data.get("travelinn_pass", ""),
            notify_numbers=data.get("notify_numbers", ""),
            is_admin=data.get("is_admin", False),
        )
        return jsonify({"id": tid})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/tenants/<int:tid>", methods=["PUT"])
@require_auth
@require_admin
def api_update_tenant(tid):
    data = request.json
    try:
        update_tenant(tid, **data)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


# ═══════════════════════════════════
# STRIPE SUBSCRIPTION
# ═══════════════════════════════════

@app.route("/subscribe/<plan>")
@require_auth
def subscribe(plan):
    """Redirect tenant to Stripe Checkout for subscription."""
    tenant = get_current_tenant()
    if not tenant:
        return redirect(url_for("login"))

    price_id = STRIPE_PRICE_BASIC if plan == "basic" else STRIPE_PRICE_PRO if plan == "pro" else None
    if not price_id:
        return "Invalid plan", 400

    try:
        # Create or reuse Stripe customer
        customer_id = tenant.get("stripe_customer_id", "")
        if not customer_id:
            customer = stripe.Customer.create(
                email=tenant["email"],
                name=tenant["name"],
                metadata={"tenant_id": str(tenant["id"]), "slug": tenant["slug"]},
            )
            customer_id = customer.id
            update_tenant(tenant["id"], stripe_customer_id=customer_id)

        checkout_session = stripe.checkout.Session.create(
            mode="subscription",
            customer=customer_id,
            payment_method_types=["card"],
            line_items=[{"price": price_id, "quantity": 1}],
            success_url=request.host_url.rstrip("/") + "/subscription/success?session_id={CHECKOUT_SESSION_ID}",
            cancel_url=request.host_url.rstrip("/") + "/subscription/cancel",
            metadata={"tenant_id": str(tenant["id"]), "plan": plan},
        )
        return redirect(checkout_session.url, code=303)
    except Exception as e:
        print(f"Stripe checkout error: {e}")
        return f"Error: {e}", 500


@app.route("/subscription/success")
@require_auth
def subscription_success():
    return render_template("subscription_success.html")


@app.route("/subscription/cancel")
@require_auth
def subscription_cancel():
    return redirect(url_for("agent_panel"))


@app.route("/stripe-webhook", methods=["POST"])
def stripe_webhook():
    """Handle Stripe webhook events for subscription lifecycle."""
    payload = request.get_data()
    sig = request.headers.get("Stripe-Signature", "")

    try:
        if STRIPE_WEBHOOK_SECRET:
            event = stripe.Webhook.construct_event(payload, sig, STRIPE_WEBHOOK_SECRET)
        else:
            event = stripe.Event.construct_from(
                stripe.util.json.loads(payload), stripe.api_key
            )
    except Exception as e:
        print(f"Stripe webhook error: {e}")
        return "Invalid signature", 400

    event_type = event["type"]
    data = event["data"]["object"]

    if event_type == "checkout.session.completed":
        tenant_id = int(data.get("metadata", {}).get("tenant_id", 0))
        plan = data.get("metadata", {}).get("plan", "basic")
        subscription_id = data.get("subscription", "")
        customer_id = data.get("customer", "")
        if tenant_id:
            update_tenant(tenant_id,
                stripe_customer_id=customer_id,
                stripe_subscription_id=subscription_id,
                subscription_status="active",
                subscription_plan=plan,
                active=True,
            )
            print(f"Stripe: tenant {tenant_id} subscribed to {plan}")

    elif event_type == "invoice.payment_succeeded":
        subscription_id = data.get("subscription", "")
        # Keep subscription active
        if subscription_id:
            for t in list_tenants():
                full = get_tenant(t["id"])
                if full and full.get("stripe_subscription_id") == subscription_id:
                    update_tenant(t["id"], subscription_status="active")
                    break

    elif event_type == "invoice.payment_failed":
        subscription_id = data.get("subscription", "")
        if subscription_id:
            for t in list_tenants():
                full = get_tenant(t["id"])
                if full and full.get("stripe_subscription_id") == subscription_id:
                    update_tenant(t["id"], subscription_status="past_due")
                    print(f"Stripe: tenant {t['id']} payment failed")
                    break

    elif event_type == "customer.subscription.deleted":
        subscription_id = data.get("id", "")
        if subscription_id:
            for t in list_tenants():
                full = get_tenant(t["id"])
                if full and full.get("stripe_subscription_id") == subscription_id:
                    update_tenant(t["id"], subscription_status="cancelled", active=False)
                    print(f"Stripe: tenant {t['id']} subscription cancelled")
                    break

    return "", 200


@app.route("/api/subscription", methods=["GET"])
@require_auth
def get_subscription():
    """Get current tenant's subscription status."""
    tenant = get_current_tenant()
    if not tenant:
        return jsonify({"error": "Not found"}), 404
    return jsonify({
        "status": tenant.get("subscription_status", "inactive"),
        "plan": tenant.get("subscription_plan", ""),
        "stripe_customer_id": tenant.get("stripe_customer_id", ""),
    })


# ═══════════════════════════════════
# HotelDO Steel auth — one-click refresh
# ═══════════════════════════════════

@app.route("/api/internal/hoteldo-refresh/start", methods=["POST"])
@require_auth
@require_admin
def hoteldo_refresh_start():
    """Mint a Steel session and return its viewer URL.

    Caller opens viewer URL in a new tab, logs into HotelDO inside
    Steel's cloud Chrome, then POSTs to /finish with the session id.
    """
    try:
        from providers.hoteldo_auth_refresh import start_session, AuthRefreshError
    except ImportError as e:
        return jsonify({"error": f"refresh module unavailable: {e}"}), 500
    try:
        result = start_session()
    except AuthRefreshError as e:
        return jsonify({"error": str(e)}), 502
    return jsonify(result)


@app.route("/api/internal/hoteldo-refresh/finish", methods=["POST"])
@require_auth
@require_admin
def hoteldo_refresh_finish():
    """Capture cookies from the logged-in Steel session + push to Railway."""
    try:
        from providers.hoteldo_auth_refresh import finish_session, AuthRefreshError
    except ImportError as e:
        return jsonify({"error": f"refresh module unavailable: {e}"}), 500
    data = request.get_json(silent=True) or {}
    sid = (data.get("session_id") or "").strip()
    expires_at = data.get("expires_at")
    if not sid or not expires_at:
        return jsonify({"error": "session_id and expires_at required"}), 400
    try:
        result = finish_session(sid, int(expires_at))
    except AuthRefreshError as e:
        return jsonify({"error": str(e)}), 502
    except Exception as e:
        return jsonify({"error": f"capture failed: {e}"}), 500
    return jsonify(result)



# ═══════════════════════════════════
# CRM — registro de ventas
# ═══════════════════════════════════
#
# El flujo tiene tres pasos y el de en medio no se puede saltar:
#
#   1. /api/crm/extraer     el usuario pega un export (o dicta un audio) y
#                           la IA propone una venta. NO se guarda como venta.
#   2. el usuario revisa    corrige lo que esté mal en la pantalla.
#   3. /api/crm/.../confirmar   ahí sí nace la venta, y se guarda además lo
#                           que la IA había propuesto para poder comparar.
#
# Ese paso 2 es la red de seguridad mientras no sabemos qué tan bien extrae,
# y al mismo tiempo es lo que va construyendo el conjunto de casos con
# respuesta correcta para medirlo. Ver docs/crm/schema_v0.sql.


@app.route("/api/crm/extraer", methods=["POST"])
@require_auth
def crm_extraer():
    data = request.json or {}
    texto = (data.get("texto") or "").strip()
    origen = (data.get("origen") or "export").strip()
    if not texto:
        return jsonify({"error": "texto requerido"}), 400
    if len(texto) > 200_000:
        return jsonify({"error": "el texto excede el limite"}), 413

    tenant = get_current_tenant() or {}
    tenant_id = tenant.get("id")
    if not tenant_id:
        return jsonify({"error": "sin franquicia"}), 403

    from crm.extraction import extraer_venta, ORIGENES
    if origen not in ORIGENES:
        return jsonify({"error": f"origen invalido, usa uno de {list(ORIGENES)}"}), 400

    try:
        venta, modelo = extraer_venta(texto, origen=origen)
    except Exception as e:
        print(f"CRM extraccion error: {e}", flush=True)
        log_error(None, "crm_extraccion", str(e), tenant_id=tenant_id)
        return jsonify({"error": "no se pudo extraer"}), 502

    propuesta = venta.model_dump(mode="json")
    extraccion_id = crear_extraccion(tenant_id, texto, origen, propuesta, modelo)
    return jsonify({
        "extraccion_id": extraccion_id,
        "propuesta": propuesta,
        "modelo": modelo,
    })


@app.route("/api/crm/extracciones", methods=["GET"])
@require_auth
def crm_listar_extracciones():
    tenant = get_current_tenant() or {}
    estatus = request.args.get("estatus", "pendiente")
    filas = listar_extracciones(tenant.get("id"), estatus)
    for f in filas:
        if f.get("created_at"):
            f["created_at"] = f["created_at"].isoformat()
    return jsonify({"extracciones": filas})


@app.route("/api/crm/extracciones/<int:extraccion_id>/confirmar", methods=["POST"])
@require_auth
def crm_confirmar(extraccion_id):
    """Aquí nace la venta. El cuerpo trae los campos tal como quedaron tras
    la revisión del usuario — iguales a la propuesta si no corrigió nada."""
    tenant = get_current_tenant() or {}
    confirmado = (request.json or {}).get("confirmado")
    if not isinstance(confirmado, dict):
        return jsonify({"error": "confirmado requerido"}), 400
    try:
        # El texto se saca aquí y no en confirmar_extraccion: db.py no habla
        # con el modelo, a propósito. Sin esto, el PDF que confirma esta
        # venta se guardaba mudo — se podía preguntar sobre un documento
        # adjuntado después, pero no sobre el que la creó.
        from crm.whatsapp_flow import _textos_de_archivos
        previa = get_extraccion(extraccion_id, tenant.get("id")) or {}
        textos = _textos_de_archivos(previa.get("archivos"))
        venta = confirmar_extraccion(extraccion_id, tenant.get("id"),
                                     confirmado, textos_por_ruta=textos)
    except ValueError as e:
        return jsonify({"error": str(e)}), 404
    except Exception as e:
        print(f"CRM confirmar error: {e}", flush=True)
        log_error(None, "crm_confirmar", str(e), tenant_id=tenant.get("id"))
        return jsonify({"error": "no se pudo guardar la venta"}), 500
    return jsonify({"venta_id": venta["id"], "folio": venta["folio"]})


@app.route("/api/crm/extracciones/<int:extraccion_id>/descartar", methods=["POST"])
@require_auth
def crm_descartar(extraccion_id):
    tenant = get_current_tenant() or {}
    ok = descartar_extraccion(extraccion_id, tenant.get("id"))
    return jsonify({"descartada": ok})


def _serializable(filas):
    """Fechas a texto y decimales a número, para que `jsonify` no reviente.

    psycopg2 devuelve `date`, `datetime` y `Decimal`, y ninguno de los tres
    sabe convertirse a JSON. Se hace en un solo lugar porque si no, cada
    ruta nueva descubre el mismo error en producción.
    """
    from datetime import date, datetime
    from decimal import Decimal

    for f in filas:
        for k, v in list(f.items()):
            if isinstance(v, (date, datetime)):
                f[k] = v.isoformat()
            elif isinstance(v, Decimal):
                f[k] = float(v)
    return filas


@app.route("/api/crm/clientes", methods=["GET"])
@require_auth
def crm_clientes():
    from db import listar_clientes
    tenant = get_current_tenant() or {}
    return jsonify({"clientes": _serializable(listar_clientes(tenant.get("id")))})


@app.route("/api/crm/comisiones", methods=["GET"])
@require_auth
def crm_comisiones():
    from db import resumen_comisiones
    tenant = get_current_tenant() or {}
    return jsonify({"comisiones": _serializable(resumen_comisiones(tenant.get("id")))})


@app.route("/api/crm/reportes", methods=["GET"])
@require_auth
def crm_reportes():
    from db import reporte_conversion
    tenant = get_current_tenant() or {}
    datos = reporte_conversion(tenant.get("id"))
    # `errores_captura` es un número, no una lista de filas: pasarlo por
    # `_serializable` lo intentaría recorrer y tronaría.
    return jsonify({k: (_serializable(v) if isinstance(v, list) else v)
                    for k, v in datos.items()})


@app.route("/api/crm/proximos", methods=["GET"])
@require_auth
def crm_proximos():
    """Lo que hay que atender: pagos que vencen y viajes que salen."""
    from db import proximos
    tenant = get_current_tenant() or {}
    datos = proximos(tenant.get("id"))
    return jsonify({k: _serializable(v) for k, v in datos.items()})


@app.route("/api/crm/ventas", methods=["GET"])
@require_auth
def crm_ventas():
    tenant = get_current_tenant() or {}
    filas = listar_ventas(tenant.get("id"))
    for f in filas:
        for campo in ("fecha_ida", "fecha_vuelta", "fecha_cierre",
                      "fecha_limite_pago", "created_at", "updated_at"):
            if f.get(campo):
                f[campo] = f[campo].isoformat()
        for campo in ("precio_venta", "costo", "comision", "abonado"):
            if f.get(campo) is not None:
                f[campo] = float(f[campo])
    return jsonify({"ventas": filas})


@app.route("/api/crm/metricas-extraccion", methods=["GET"])
@require_auth
def crm_metricas_extraccion():
    """Qué tan bien extrae la IA, campo por campo, según las correcciones
    reales de los usuarios. Sale gratis del propio uso: nadie etiqueta nada
    aparte. Ver db.calidad_extraccion para por qué se separan los campos de
    fondo de los de forma."""
    tenant = get_current_tenant() or {}
    return jsonify(calidad_extraccion(tenant.get("id")))


# ═══════════════════════════════════
# CRM — subir una conversación desde el teléfono
# ═══════════════════════════════════
#
# WhatsApp exporta las conversaciones en .zip y ni Twilio ni Meta aceptan ese
# tipo de archivo, así que un export reenviado al bot llega sin adjunto. El
# navegador no tiene esa restricción: el bot manda una liga firmada, el
# usuario la abre desde la misma conversación, elige el archivo y se sube.
# El resumen y la confirmación siguen ocurriendo por WhatsApp.
# Ver crm/subida.py para el porqué de que la liga no pida contraseña.

MAX_SUBIDA = 25 * 1024 * 1024


@app.route("/subir/<token>", methods=["GET"])
def crm_subir_form(token):
    from crm.subida import leer_token, pagina
    try:
        leer_token(token)
    except ValueError as e:
        return pagina(str(e), "error"), 400
    return pagina()


@app.route("/subir/<token>", methods=["POST"])
def crm_subir(token):
    from crm.subida import leer_token, pagina
    from crm.media import MediaNoSoportado
    from crm.whatsapp_flow import manejar_archivo

    try:
        tenant_id, vendedor_id = leer_token(token)
    except ValueError as e:
        return pagina(str(e), "error"), 400

    archivo = request.files.get("archivo")
    if not archivo or not archivo.filename:
        return pagina("Selecciona un archivo para continuar.", "error"), 400

    datos = archivo.read(MAX_SUBIDA + 1)
    if len(datos) > MAX_SUBIDA:
        return pagina("El archivo excede el tamaño permitido. Exporta la conversación sin multimedia e inténtalo de nuevo.", "error"), 413

    tenant = get_tenant(tenant_id)
    vendedor = get_vendedor(vendedor_id, tenant_id)
    if not tenant or not vendedor:
        return pagina("Este enlace ya no es válido.", "error"), 404

    # Mismo camino que un adjunto de WhatsApp: un PDF se guarda y se le manda
    # al modelo tal cual; un export se lee para sacar el texto.
    from crm import traza
    try:
        with traza.abrir(tenant_id, vendedor_id,
                         mensaje=f"[subida] {archivo.filename}"):
            respuesta = manejar_archivo(tenant, vendedor, datos,
                                        archivo.filename,
                                        archivo.mimetype or "")
    except MediaNoSoportado as e:
        return pagina(str(e), "error"), 400
    except Exception as e:
        print(f"CRM subida error: {e}", flush=True)
        log_error(None, "crm_subida", str(e), tenant_id=tenant_id)
        return pagina("No fue posible procesar el archivo. Inténtalo de nuevo "
                      "en un momento.", "error"), 502

    numero = vendedor.get("whatsapp") or ""
    if numero and not numero.startswith("whatsapp:"):
        numero = "whatsapp:" + numero
    _responder_vendedor(tenant, numero, respuesta,
                        mensaje=f"[archivo] {archivo.filename}")

    return pagina("Archivo recibido. Te enviamos el resumen por WhatsApp "
                  "para que lo confirmes.", "ok")


@app.route("/api/crm/ventas/<int:venta_id>/documentos", methods=["GET"])
@require_auth
def crm_documentos(venta_id):
    tenant = get_current_tenant() or {}
    filas = listar_documentos(venta_id, tenant.get("id"))
    for f in filas:
        if f.get("created_at"):
            f["created_at"] = f["created_at"].isoformat()
        # La ruta en disco no sale del servidor: se expone el endpoint que lo
        # sirve, no dónde está guardado.
        f.pop("url", None)
        f["descarga"] = f"/api/crm/documentos/{f['id']}"
    return jsonify({"documentos": filas})


@app.route("/d/<token>", methods=["GET"])
def descargar_documento_firmado(token):
    """Sirve un documento con una liga firmada, sin sesión.

    Es la única forma de que WhatsApp pueda adjuntar el archivo: Twilio lo
    descarga por URL y no tiene cuenta en el panel. La firma lleva dentro
    qué documento y de qué franquicia, así que cambiar el número de la
    dirección no sirve de nada.
    """
    from crm import almacen
    from crm.descarga import leer_token
    from crm.subida import pagina

    try:
        documento_id, tenant_id = leer_token(token)
    except ValueError as e:
        return pagina(str(e), "error"), 400

    doc = get_documento(documento_id, tenant_id)
    if not doc:
        return pagina("Ese documento ya no está disponible.", "error"), 404

    # Un documento no siempre es un archivo subido: puede ser una liga que
    # mandaron por WhatsApp (el itinerario vive en el sitio del mayorista, no
    # en nuestro disco). `almacen.leer` solo sabe abrir rutas del volumen; si
    # lo que se guardó es una URL, se manda para allá directo.
    if (doc["url"] or "").startswith(("http://", "https://")):
        return redirect(doc["url"])

    try:
        datos = almacen.leer(doc["url"])
    except Exception:
        return pagina("No pude abrir ese archivo.", "error"), 404
    from io import BytesIO
    return send_file(BytesIO(datos), as_attachment=True,
                     download_name=doc["nombre_archivo"])


@app.route("/api/crm/documentos/<int:documento_id>", methods=["GET"])
@require_auth
def crm_descargar_documento(documento_id):
    """Sirve un archivo de la franquicia.

    Va por aquí y no por una liga pública a propósito: un voucher trae
    nombre, teléfono y a veces datos de pasaporte de un cliente que no es
    nuestro. Con almacenamiento público, cualquiera con la liga entra; así,
    solo quien tiene sesión de esa franquicia. La consulta filtra por tenant
    en el join, de modo que un id adivinado de otra agencia no devuelve nada.
    """
    from crm import almacen
    tenant = get_current_tenant() or {}
    doc = get_documento(documento_id, tenant.get("id"))
    if not doc:
        return jsonify({"error": "no encontrado"}), 404

    # Ídem que en /d/<token>: si el documento es una liga y no un archivo
    # subido, no vive en el volumen — se manda al usuario directo al sitio
    # original.
    if (doc["url"] or "").startswith(("http://", "https://")):
        return redirect(doc["url"])

    try:
        ruta = almacen.ruta_absoluta(doc["url"])
    except almacen.ArchivoNoEncontrado:
        return jsonify({"error": "el archivo ya no esta disponible"}), 410

    # as_attachment=False (inline), no True: el link del panel abre en pestaña
    # nueva para VERLO, no para descargarlo. Con `attachment` el navegador
    # trata la respuesta como una descarga forzada, y Chrome tronaba con
    # "Failed to load PDF document." al intentar previsualizar igual un PDF
    # perfectamente válido — se comprobó byte por byte que el archivo
    # guardado no tenía nada roto; era la cabecera, no el archivo.
    return send_file(ruta, as_attachment=False,
                     download_name=doc.get("nombre_archivo") or "documento")


@app.route("/api/crm/documentos/<int:documento_id>", methods=["DELETE"])
@require_auth
def crm_eliminar_documento(documento_id):
    """Quita un documento adjuntado por error a una venta de esta franquicia.

    Borrado real: a diferencia de cancelar una venta, un documento mal
    adjuntado no es un hecho de negocio que valga conservar para reportes.
    """
    from crm import almacen
    tenant = get_current_tenant() or {}
    borrado = eliminar_documento(documento_id, tenant.get("id"))
    if not borrado:
        return jsonify({"error": "no encontrado"}), 404

    # El archivo del disco se borra después de la fila, no antes: si el
    # archivo ya no estaba (se movió, se perdió), la fila de la base —que es
    # lo que en verdad importa, lo que ve el usuario— igual se limpia.
    if not (borrado["url"] or "").startswith(("http://", "https://")):
        almacen.borrar(borrado["url"])

    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(debug=True, port=5007)
