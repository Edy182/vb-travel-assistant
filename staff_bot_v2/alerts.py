# -*- coding: utf-8 -*-
"""Failure alerts to the administrator (document 43; the design is document 05 section 12 and document 20 section 6, built 2026-10-08).

Until now a failure left a trace, a dead-letter entry and a short message to the person, and NOBODY was told: it was noticed by reading the chat. This tells the administrator (Edgar), in
Slack, when:
  - a turn fails with an unexpected error (`unexpected_failure`), or 3 do within 10 minutes of a franchise (`repeated_failures`, the one to act on);
  - a message reaches the dead-letter queue and needs manual review (`dead_letter`);
  - Anthropic rejects calls because of ITS spend cap (`provider_cap`: the bot answers «no disponible» in EVERY franchise);
  - a franchise reaches its own daily or monthly AI budget (`budget_exceeded`).

Three rules that do not bend:
  1. **No client data ever leaves in an alert.** Franchise name, kind, the exception's CLASS and where it happened (file, line, function). Never the exception's message (it can carry a name, an amount
     or a SQL value), never what the person wrote.
  2. **An alert never breaks a turn.** Every failure to send is logged and swallowed, and the send has a short timeout.
  3. **The same alert is not repeated** inside its quiet period (30 minutes for failures, 6 hours for Anthropic's cap, 12 hours for a franchise's budget), so a crash loop is one message, not a hundred.

Deviation from the design, declared: document 05 says «alert if it happens while writing, or if 3 happen in 10 minutes». The code cannot tell whether a failure happened while writing, so EVERY unexpected
failure alerts (deduplicated); with the current volume that is the safer side, and it can be narrowed when there is data on what failures look like.

The sender is a Slack incoming webhook (`ALERT_WEBHOOK_URL`): it does not depend on WhatsApp, which is exactly what may be down when an alert matters. Without the variable the alerts are off and the
service says so at start. The in-memory state (quiet periods, the window of failures) is per process, which is fine for the one worker that runs turns (document 26)."""
from __future__ import annotations

import logging
import os
import time
import traceback
from collections import defaultdict, deque
from typing import Callable, Protocol

import requests

log = logging.getLogger(__name__)

WINDOW_SECONDS = 600
BURST = 3
QUIET_SECONDS = {"unexpected_failure": 1800, "repeated_failures": 1800, "dead_letter": 1800, "outbound_failed": 1800, "undelivered": 1800, "provider_cap": 6 * 3600, "budget_exceeded": 12 * 3600,
                 "web_error": 1800, "voice_failures": 1800, "voice_key": 6 * 3600, "scraper_degraded": 6 * 3600}


class Sender(Protocol):
    def send(self, text: str) -> None: ...


class SlackWebhook:
    """Posts `{"text": ...}` to a Slack incoming webhook."""

    def __init__(self, url: str, timeout: float = 5.0):
        self._url, self._timeout = url, timeout

    def send(self, text: str) -> None:
        response = requests.post(self._url, json={"text": text}, timeout=self._timeout)
        if response.status_code != 200:
            raise RuntimeError(f"Slack answered HTTP {response.status_code}")


def where(error: BaseException) -> str:
    """Where it happened, with no values: the deepest frame of OUR code (`nodes/payment_tools.py:123 in record_payment`), else the exception's own last frame."""
    frames = traceback.extract_tb(error.__traceback__)
    ours = [f for f in frames if "staff_bot_v2" in f.filename.replace("\\", "/") and "/tests/" not in f.filename.replace("\\", "/")]
    frame = (ours or frames or [None])[-1]
    if frame is None:
        return "?"
    name = frame.filename.replace("\\", "/").split("staff_bot_v2/")[-1]
    return f"{name}:{frame.lineno} in {frame.name}"


class Alerts:
    def __init__(self, sender: Sender, clock: Callable[[], float] = time.monotonic, on_send_failure: Callable[[], None] | None = None):
        self._sender, self._clock, self._on_send_failure = sender, clock, on_send_failure
        self._last: dict[tuple, float] = {}
        self._failures: dict[int | None, deque[float]] = defaultdict(deque)
        self._voice: dict[int | None, deque[float]] = defaultdict(deque)

    def _quiet(self, key: tuple, kind: str) -> bool:
        """True (and nothing is recorded) when the same alert went out recently; otherwise records it as sent now."""
        now = self._clock()
        sent = self._last.get(key)
        if sent is not None and now - sent < QUIET_SECONDS[kind]:
            return True
        self._last[key] = now
        return False

    def notify(self, kind: str, *, franchise: str, tenant_id: int | None = None, error: BaseException | None = None, scope: str = "", urgent: bool = False) -> bool:
        """Sends the alert unless it is inside its quiet period. Returns whether it was sent. Never raises. `scope` is a short text that WE wrote (a route, «HTTP 429»), never an exception's message."""
        try:
            if kind == "voice_failure":
                now = self._clock()
                window = self._voice[tenant_id]
                window.append(now)
                while window and now - window[0] > WINDOW_SECONDS:
                    window.popleft()
                if urgent:
                    kind = "voice_key"
                elif len(window) >= BURST:
                    kind = "voice_failures"
                else:
                    return False                                       # one or two failed notes are the network; three in ten minutes are a problem
            if kind == "unexpected_failure":
                now = self._clock()
                window = self._failures[tenant_id]
                window.append(now)
                while window and now - window[0] > WINDOW_SECONDS:
                    window.popleft()
                if len(window) >= BURST:
                    kind = "repeated_failures"
            count = len(self._voice[tenant_id]) if kind.startswith("voice") else (len(self._failures[tenant_id]) if tenant_id in self._failures else 0)
            text = self._text(kind, franchise, error, scope, count)
            key = (kind, None if kind in ("provider_cap", "voice_key") else tenant_id, type(error).__name__ if kind == "unexpected_failure" else scope)
            if self._quiet(key, kind):
                return False
            self._sender.send(text)
            return True
        except Exception:  # noqa: BLE001 - an alert must never break a turn
            log.exception("alert %s not sent", kind)
            if self._on_send_failure is not None:
                try:
                    self._on_send_failure()                            # the delivery itself failed: report it through the heartbeat's own channels (document 43)
                except Exception:  # noqa: BLE001
                    log.exception("could not report the failed alert delivery")
            return False

    @staticmethod
    def _text(kind: str, franchise: str, error: BaseException | None, scope: str, count: int) -> str:
        if kind == "unexpected_failure":
            return (f"⚠️ *Fallo inesperado del bot* · {franchise}\nTipo: `{type(error).__name__}` en `{where(error)}`\n"
                    "La persona recibió la respuesta corta de error y el mensaje quedó en la cola para reintento.")
        if kind == "repeated_failures":
            return (f"🚨 *{count} fallos del bot en {WINDOW_SECONDS // 60} minutos* · {franchise}\nÚltimo: `{type(error).__name__}` en `{where(error)}`\n"
                    "Esto ya no es un tropiezo aislado: hay que mirarlo.")
        if kind == "dead_letter":
            return (f"📥 *Un mensaje pasó a revisión manual* · {franchise}\nNo se perdió: sigue en la cola (`inbox`, `failed_at`). Se agotaron los reintentos y la persona no tuvo respuesta completa.")
        if kind == "outbound_failed":
            return (f"📤 *Un mensaje no salió y se agotaron los reintentos* · {franchise}\nMotivo: {scope or 'desconocido'}.\n"
                    "La persona no recibió esa respuesta o ese aviso; sigue en la cola (`outbox`, estado `failed`) para revisarlo.")
        if kind == "undelivered":
            return (f"📭 *Twilio aceptó un mensaje pero no llegó* · {franchise}\nMotivo: {scope or 'desconocido'} (el código 63016 suele ser que la ventana de 24 horas estaba cerrada).\n"
                    "La persona no lo recibió; el estado queda en `outbox.delivery_status`.")
        if kind == "provider_cap":
            return ("🛑 *Anthropic rechazó llamadas por su tope de gasto*\nEl bot contesta «no disponible» en TODAS las franquicias hasta que se suba el tope o llegue el día 1 del mes.")
        if kind == "web_error":
            return (f"🌐 *Error 500 en el panel o el webhook* · {franchise}\nRuta: `{scope}`\nTipo: `{type(error).__name__}` en `{where(error)}`\n"
                    "Quien lo pidió vio un error; el servidor sigue arriba.")
        if kind == "voice_failures":
            return (f"🎙️ *{count} notas de voz sin transcribir en {WINDOW_SECONDS // 60} minutos* · {franchise}\nÚltimo motivo: {scope or 'desconocido'}.\n"
                    "Las personas recibieron «no pude entender el audio»; el texto sigue funcionando.")
        if kind == "voice_key":
            return (f"🔑 *Gemini rechazó la llave de las notas de voz* ({scope or 'HTTP 401/403'})\nLas notas de voz no funcionan en NINGUNA franquicia hasta que se corrija `GEMINI_API_KEY` "
                    "(revocada, sin saldo o sin permiso).")
        if kind == "scraper_degraded":
            return (f"🧩 *Una plataforma devolvió datos incompletos*\n{scope}\n"
                    "Suele ser que el portal cambió su página y el scraper ya no lee un campo. Las cotizaciones salen con lo que haya; conviene revisarlo (`providers/`).")
        if kind == "budget_exceeded":
            return f"💸 *{franchise} llegó a su presupuesto {scope or ''} de IA*\nEl bot le contesta «no disponible» hasta que se renueve; no afecta a las demás franquicias."
        raise ValueError(kind)


_alerts: Alerts | None = None


def configure(alerts: Alerts | None) -> None:
    """Called once by the service at start (and by tests). `None` turns the alerts off."""
    global _alerts
    _alerts = alerts


def from_env(env=None, on_send_failure: Callable[[], None] | None = None) -> Alerts | None:
    """An `Alerts` over the Slack webhook of `ALERT_WEBHOOK_URL`, or None if it is not set (alerts off). A URL that is not https is refused: an alert is never sent in the clear."""
    url = ((env if env is not None else os.environ).get("ALERT_WEBHOOK_URL") or "").strip()
    if not url:
        return None
    if not url.startswith("https://"):
        log.warning("ALERT_WEBHOOK_URL is not an https address: alerts stay off")
        return None
    return Alerts(SlackWebhook(url), on_send_failure=on_send_failure)


def franchise_name(conn, tenant_id: int | None) -> str:
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM tenants WHERE id = %s", (tenant_id,))
            row = cur.fetchone()
        return row[0] if row else f"franquicia #{tenant_id}"
    except Exception:  # noqa: BLE001 - the connection may be in a failed transaction: the alert still goes, with the number
        return f"franquicia #{tenant_id}"


def notify_platform(platform: str, scope: str) -> None:
    """A platform's scraper returned poor data (`scraper_health`). Not tied to a franchise or a connection; `scope` is a sentence WE wrote, with no client data. A no-op while the alerts are off; never raises."""
    alerts = _alerts
    if alerts is None:
        return
    try:
        alerts.notify("scraper_degraded", franchise="plataformas", scope=scope)
    except Exception:  # noqa: BLE001
        log.exception("alert for platform %s not sent", platform)


def notify(kind: str, conn, tenant_id: int | None, *, error: BaseException | None = None, scope: str = "", urgent: bool = False) -> None:
    """The call the rest of the code makes. A no-op while the alerts are off; never raises."""
    alerts = _alerts
    if alerts is None:
        return
    try:
        name = franchise_name(conn, tenant_id) if tenant_id is not None else "sin sesión"
        alerts.notify(kind, franchise=name, tenant_id=tenant_id, error=error, scope=scope, urgent=urgent)
    except Exception:  # noqa: BLE001
        log.exception("alert %s not sent", kind)
