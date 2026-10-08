# -*- coding: utf-8 -*-
"""Voice notes: the bot understands them (document 41; the decisions of documents 05 section 14 and 06 «Audio as an input channel»).

Audio is a CHANNEL, not a request: the voice note is turned into text BEFORE the graph, and the graph receives text marked `channel_source: audio` (the router already prefers «unclear» when a
key word of a transcription is doubtful). This file is that step, in the worker (the webhook only stores the note: Twilio waits 15 seconds for it, a transcription may take more):

    webhook stores the note (source = 'audio', the media in `attachment`)  ->  burst  ->  `prepare` (here): download, transcribe, say what was heard  ->  the graph

What it does, and why (document 41):
- **The audio is not kept.** It is downloaded, transcribed and dropped; the transcript is stored in the inbox as the text of that message (it is what «the person's previous messages» read).
- **The provider is behind `Transcriber`**: one small interface, one implementation per provider (`GeminiTranscriber`), chosen by which key is present. Changing the provider touches only this file and the one line of the service.
  Gemini 2.5 Flash was the first measured (9 notes of one voice, every name, amount and date right; `evals/voice/compare_providers.py`).
- **No confidence score from this provider, and no prompt** (the transcription model takes none), so the gate of document 06 («low confidence: ask to repeat») is made of what remains: an EMPTY text is «no escuché nada»,
  and for EVERY voice note the first message says what was understood («Entendí: «...»»), the only check a query has (a write is also confirmed with its
  summary). The recogniser gets a SHORT list of the names it is likely to hear (document 41, «The first real start»): the franchise's own recent clients, its suppliers and the destinations of its operations,
  built at every note FROM ITS OWN DATABASE (nothing to set up per franchise, nothing of another franchise): the practice for proper names is contextual biasing with a lean list
  of likely terms, not a long one (an over-long list makes the recogniser hear the names where they are not). Measured: names 8/10 without the list, 10/10 with it.
- **Every failure has its own message** and nothing doubtful reaches the router: a note too long, with no speech, partly inaudible, that the provider could not read, or that arrives when voice is off.
- **The spend is logged** like a model call (`llm_traces`, node `transcribe_audio`) and the franchise's budget is checked first.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from typing import Callable, Protocol

import requests
from pydantic import BaseModel

from staff_bot_v2 import alerts, llm, spend

log = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 300_000    # about two minutes of a WhatsApp voice note (Opus, ~2.5 KB a second): a longer one is not a voice note to the bot but a recording
NO_SPEECH = "[sin voz]"
INAUDIBLE = "[inaudible]"
RETRY_SECONDS = 8
GEMINI_MODEL = "gemini-3.5-transcribe"   # Google's model made only to transcribe (2026-10-08): it takes a vocabulary list of its own; the general models (gemini-3.1-flash-lite, the first choice) have to be told the names in a prompt
LANGUAGE = "es-419"                      # Latin American Spanish: the page of the model lists es-419 and es-US, not es-MX
MAX_TERMS = 100                          # "up to 1,000 terms, best results with up to 100" (the page of the model); a lean list also keeps the names from being heard where they are not
# Price per million tokens of AUDIO input and of text output, from the pricing page of 2026-10-08 (`llm.USD_PRICE_PER_MILLION` holds text prices): about $0.005 a minute in all
AUDIO_PRICES = {"gemini-3.5-transcribe": (2.00, 12.00), "gemini-3.1-flash-lite": (0.50, 1.50)}

AUDIO_NOT_UNDERSTOOD = "Todavía no entiendo audios. Escríbeme el mensaje o mándame el archivo."
TOO_LONG = "Ese audio es muy largo. Mándame audios de hasta dos minutos, o escríbeme el mensaje."
NOT_HEARD = "No escuché nada en ese audio. ¿Me lo mandas otra vez?"
PARTLY_INAUDIBLE = "No alcancé a oír bien una parte de ese audio: «{heard}». ¿Me lo repites o me lo escribes?"
FAILED = "No pude escuchar ese audio. Escríbeme el mensaje, por favor."
UNAVAILABLE = "Algo falló de mi lado. Intenta de nuevo en un momento."
HEARD = "Entendí: «{text}»"

class Transcript(BaseModel):
    text: str


@dataclass(frozen=True)
class Heard:
    text: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    latency_seconds: float


class Transcriber(Protocol):
    provider: str
    model: str

    def transcribe(self, audio: bytes, mime: str, terms: list[str] | None = None) -> Heard: ...


class TranscriptionError(Exception):
    """The provider could not give a text (timeout, error, no text in the answer)."""


class GeminiTranscriber:
    """`gemini-3.5-transcribe` through the Interactions endpoint: the audio, the language and the list of expected terms (`custom_vocabulary`); verbatim, no prompt. The answer is read from
    `steps` (the `model_output` ones): the text of each part. The cost comes from the tokens it reports (audio in, text out) at `AUDIO_PRICES`."""
    provider, model = "google", GEMINI_MODEL

    def __init__(self, api_key: str, model: str = GEMINI_MODEL, timeout: float = 60.0, retries: int = 1):
        self._key, self.model, self._timeout, self._retries = api_key, model, timeout, retries

    def transcribe(self, audio: bytes, mime: str, terms: list[str] | None = None) -> Heard:
        import base64
        config = {"language_codes": [LANGUAGE], "mode": {"type": "verbatim"}}
        if terms:
            config["custom_vocabulary"] = terms[:MAX_TERMS]
        body = {"model": self.model, "input": [{"type": "audio", "data": base64.b64encode(audio).decode("ascii"), "mime_type": mime or "audio/ogg"}],
                "generation_config": {"transcription_config": config}}
        started = time.perf_counter()
        response = None
        for attempt in range(self._retries + 1):
            try:
                response = requests.post("https://generativelanguage.googleapis.com/v1beta/interactions", headers={"x-goog-api-key": self._key}, json=body, timeout=self._timeout)
            except requests.RequestException as error:
                if attempt == self._retries:
                    raise TranscriptionError(f"the provider did not answer: {type(error).__name__}") from error
                continue
            if response.status_code in (429, 500, 502, 503, 504) and attempt < self._retries:
                time.sleep(RETRY_SECONDS)   # the model allows 10 requests a minute at the first billing tier: a busy minute is worth a wait
                continue
            break
        if response is None or response.status_code != 200:
            raise TranscriptionError(f"the provider answered HTTP {getattr(response, 'status_code', '?')}")
        payload = response.json()
        parts = []
        for step in payload.get("steps") or []:
            if step.get("type") == "model_output":
                content = step.get("content")
                parts += [part["text"] for part in (content if isinstance(content, list) else [content]) if isinstance(part, dict) and part.get("text")]
        if not parts and payload.get("status") != "completed":
            raise TranscriptionError("the provider's answer had no text")
        usage = payload.get("usage") or {}
        detail = (usage.get("model_invocation_token_counts") or [{}])[0]
        audio_tokens = sum(int(t.get("tokens", 0)) for t in (detail.get("prompt_tokens_details") or []) if t.get("modality") == "audio") or int(usage.get("total_input_tokens", 0))
        text_tokens = sum(int(t.get("tokens", 0)) for t in (detail.get("candidates_tokens_details") or [])) or int(usage.get("total_output_tokens", 0))
        price_in, price_out = AUDIO_PRICES.get(self.model, AUDIO_PRICES[GEMINI_MODEL])   # an unknown model is priced like the default: the log can be wrong, the call is not stopped
        return Heard(" ".join(parts).strip(), audio_tokens, text_tokens, (audio_tokens * price_in + text_tokens * price_out) / 1_000_000, time.perf_counter() - started)


def expected_terms(conn, tenant_id: int, limit: int = MAX_TERMS) -> list[str]:
    """The names the recogniser is likely to hear in a note of THIS franchise, built from its own database at every note (nothing to set up per franchise, nothing of another one): the clients of
    its most recently touched operations first, then its suppliers, then the destinations of its operations. Without repeats, at most `limit`. A short list of likely terms beats a long one
    (document 41): the client list of a big franchise is cut to its latest."""
    terms: list[str] = []

    def add(rows):
        for (value,) in rows:
            name = " ".join((value or "").split())
            if name and name.lower() not in {t.lower() for t in terms} and len(terms) < limit:
                terms.append(name)

    with conn.cursor() as cur:
        cur.execute("SELECT c.name FROM clients c JOIN operations o ON o.client_id = c.id WHERE c.tenant_id = %s AND o.tenant_id = %s GROUP BY c.name ORDER BY MAX(o.updated_at) DESC LIMIT %s",
                    (tenant_id, tenant_id, limit))
        add(cur.fetchall())
        cur.execute("SELECT name FROM suppliers WHERE tenant_id = %s AND deleted_at IS NULL ORDER BY updated_at DESC LIMIT %s", (tenant_id, limit))
        add(cur.fetchall())
        cur.execute("SELECT destination FROM operations WHERE tenant_id = %s AND destination <> '' GROUP BY destination ORDER BY MAX(updated_at) DESC LIMIT %s", (tenant_id, limit))
        add(cur.fetchall())
    conn.commit()
    return terms


def from_env(env=None) -> Transcriber | None:
    """The provider the keys of the environment allow, or None (voice off: the note is answered with `AUDIO_NOT_UNDERSTOOD`)."""
    env = os.environ if env is None else env
    key = (env.get("GEMINI_API_KEY") or "").strip()
    return GeminiTranscriber(key) if key else None


@dataclass(frozen=True)
class Outcome:
    """What a voice note gave: its text, or the message to say instead (never both)."""
    text: str | None = None
    say: str | None = None
    cost_usd: float = 0.0


def classify(heard_text: str) -> Outcome:
    """The text of a transcription, or the reason it cannot go on: no speech, or a part that was not heard."""
    text = " ".join((heard_text or "").split())
    if not text or text.lower() == NO_SPEECH:
        return Outcome(say=NOT_HEARD)
    if INAUDIBLE in text.lower():
        return Outcome(say=PARTLY_INAUDIBLE.format(heard=text[:200]))
    return Outcome(text=text)


def listen(conn, user: dict, audio: bytes, mime: str, transcriber: Transcriber | None) -> Outcome:
    """One voice note to its outcome. Raises only what `spend.check_budget` raises (the caller says «not available», like for any model call)."""
    if transcriber is None:
        return Outcome(say=AUDIO_NOT_UNDERSTOOD)
    if len(audio) > MAX_AUDIO_BYTES:
        return Outcome(say=TOO_LONG)
    spend.check_budget(conn, user["tenant_id"])
    try:
        heard = transcriber.transcribe(audio, mime, expected_terms(conn, user["tenant_id"]))
    except TranscriptionError as error:
        log.warning("voice: the transcription failed (%s)", error)
        reason = str(error)       # our own text («the provider answered HTTP 429»): no client data in it
        alerts.notify("voice_failure", conn, user["tenant_id"], error=error, scope=reason[:80], urgent=("HTTP 401" in reason or "HTTP 403" in reason))
        return Outcome(say=FAILED)
    spend.log_call(conn, user["tenant_id"], "transcribe_audio",
                   llm.CallResult(output=Transcript(text=heard.text), provider=transcriber.provider, model=transcriber.model, input_tokens=heard.input_tokens,
                                  output_tokens=heard.output_tokens, cost_usd=heard.cost_usd, latency_seconds=heard.latency_seconds, attempts=1),
                   salesperson_id=user["salesperson_id"])
    outcome = classify(heard.text)
    return Outcome(outcome.text, outcome.say, heard.cost_usd)


def is_voice(message: dict) -> bool:
    attachment = message.get("attachment") or {}
    return message.get("source") == "audio" and "url" in attachment


def prepare(conn, user: dict, batch: list[dict], fetch: Callable[[dict], bytes], transcriber: Transcriber | None) -> tuple[list[dict], list[str]]:
    """The burst with its voice notes turned into text. Returns (the messages that go on, the messages to say first): a note that could not be understood is dropped and its reason said; the
    messages of text and files are left as they were. A heard note becomes a text message (the audio is not kept) and adds «Entendí: «...»» to what is said first."""
    kept, say = [], []
    for message in batch:
        if not is_voice(message):
            kept.append(message)
            continue
        try:
            audio = fetch(message["attachment"])
        except Exception:   # the media of a webhook can be gone or refuse the download; a failed fetch is a failed note, not a failed turn
            log.exception("voice: the audio of message %s could not be downloaded", message.get("id"))
            say.append(FAILED)
            continue
        try:
            outcome = listen(conn, user, audio, message["attachment"].get("mime") or "audio/ogg", transcriber)
        except (spend.BudgetExceeded, spend.ProviderCapError):
            say.append(UNAVAILABLE)
            continue
        if outcome.text is None:
            say.append(outcome.say or FAILED)
            continue
        with conn.cursor() as cur:   # the transcript is the message's text from now on (what the person's previous messages are read from)
            cur.execute("UPDATE inbox SET text = %s WHERE id = %s", (outcome.text, message["id"]))
        conn.commit()
        kept.append({**message, "text": outcome.text, "attachment": None})
        say.append(HEARD.format(text=outcome.text))
    return kept, say


__all__ = ["AUDIO_NOT_UNDERSTOOD", "GeminiTranscriber", "Heard", "Outcome", "Transcriber", "TranscriptionError", "classify", "expected_terms", "from_env", "is_voice", "listen", "prepare"]
