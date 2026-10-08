# -*- coding: utf-8 -*-
"""Voice notes: the bot understands them (document 41; the decisions of documents 05 section 14 and 06 «Audio as an input channel»).

Audio is a CHANNEL, not a request: the voice note is turned into text BEFORE the graph, and the graph receives text marked `channel_source: audio` (the router already prefers «unclear» when a
key word of a transcription is doubtful). This file is that step, in the worker (the webhook only stores the note: Twilio waits 15 seconds for it, a transcription may take more):

    webhook stores the note (source = 'audio', the media in `attachment`)  ->  burst  ->  `prepare` (here): download, transcribe, say what was heard  ->  the graph

What it does, and why (document 41):
- **The audio is not kept.** It is downloaded, transcribed and dropped; the transcript is stored in the inbox as the text of that message (it is what «the person's previous messages» read).
- **The provider is behind `Transcriber`**: one small interface, one implementation per provider (`GeminiTranscriber`), chosen by which key is present. Changing the provider touches only this file and the one line of the service.
  Gemini 2.5 Flash was the first measured (9 notes of one voice, every name, amount and date right; `evals/voice/compare_providers.py`).
- **No confidence score from this provider**, so the gate of document 06 («low confidence: ask to repeat») is made of what the design already had: the model that transcribes writes `[inaudible]` for a
  part it did not hear and the person is asked to repeat; and for EVERY voice note the first message says what was understood («Entendí: «...»»), the only check a query has (a write is also confirmed with its
  summary). No names of the franchise are sent as hints: they did not improve a single note in the test and they are personal data going to a third party.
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

from staff_bot_v2 import llm, spend

log = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 300_000    # about two minutes of a WhatsApp voice note (Opus, ~2.5 KB a second): a longer one is not a voice note to the bot but a recording
NO_SPEECH = "[sin voz]"
INAUDIBLE = "[inaudible]"
GEMINI_MODEL = "gemini-3.1-flash-lite"   # 2026-10-07: gemini-2.5-flash, the first one measured, is "no longer available to new users" (HTTP 404 with a key of a new project); the cheapest current one
# gave the same result as the newest on the nine notes (documents 41): price and speed decide
# AUDIO input and output price per million tokens, from the pricing page of 2026-10-07 (`llm.USD_PRICE_PER_MILLION` holds the TEXT prices, which a transcription barely uses)
AUDIO_PRICES = {"gemini-3.1-flash-lite": (0.50, 1.50), "gemini-3.8-flash": (3.00, 12.00), "gemini-2.5-flash": (1.00, 2.50)}

AUDIO_NOT_UNDERSTOOD = "Todavía no entiendo audios. Escríbeme el mensaje o mándame el archivo."
TOO_LONG = "Ese audio es muy largo. Mándame audios de hasta dos minutos, o escríbeme el mensaje."
NOT_HEARD = "No escuché nada en ese audio. ¿Me lo mandas otra vez?"
PARTLY_INAUDIBLE = "No alcancé a oír bien una parte de ese audio: «{heard}». ¿Me lo repites o me lo escribes?"
FAILED = "No pude escuchar ese audio. Escríbeme el mensaje, por favor."
UNAVAILABLE = "Algo falló de mi lado. Intenta de nuevo en un momento."
HEARD = "Entendí: «{text}»"

INSTRUCTION = ("Transcribe literalmente, en español de México, esta nota de voz de una agente de viajes a su asistente. Escribe exactamente lo que dice, sin resumir, sin corregir y sin agregar nada. "
               f"Escribe los montos y las fechas como se dicen. Si una parte no se entiende, escribe {INAUDIBLE} en su lugar y no la adivines. Si no hay voz, responde exactamente {NO_SPEECH}. "
               "Responde SOLO con la transcripción.")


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

    def transcribe(self, audio: bytes, mime: str) -> Heard: ...


class TranscriptionError(Exception):
    """The provider could not give a text (timeout, error, no text in the answer)."""


class GeminiTranscriber:
    provider, model = "google", GEMINI_MODEL

    def __init__(self, api_key: str, model: str = GEMINI_MODEL, timeout: float = 60.0, retries: int = 1):
        self._key, self.model, self._timeout, self._retries = api_key, model, timeout, retries

    def transcribe(self, audio: bytes, mime: str) -> Heard:
        import base64
        body = {"contents": [{"parts": [{"text": INSTRUCTION}, {"inline_data": {"mime_type": mime or "audio/ogg", "data": base64.b64encode(audio).decode("ascii")}}]}],
                "generationConfig": {"temperature": 0, "thinkingConfig": {"thinkingBudget": 0}}}   # no thinking: a transcription needs none, and thinking tokens are billed as output
        started = time.perf_counter()
        response = None
        for attempt in range(self._retries + 1):
            try:
                response = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent", headers={"x-goog-api-key": self._key}, json=body, timeout=self._timeout)
            except requests.RequestException as error:
                if attempt == self._retries:
                    raise TranscriptionError(f"the provider did not answer: {type(error).__name__}") from error
                continue
            if response.status_code in (429, 500, 502, 503, 504) and attempt < self._retries:
                time.sleep(2)
                continue
            break
        if response is None or response.status_code != 200:
            raise TranscriptionError(f"the provider answered HTTP {getattr(response, 'status_code', '?')}")
        payload = response.json()
        try:
            text = "".join(part.get("text", "") for part in payload["candidates"][0]["content"]["parts"]).strip()
        except (KeyError, IndexError, TypeError) as error:
            raise TranscriptionError("the provider's answer had no text") from error
        usage = payload.get("usageMetadata", {})
        prompt, output = int(usage.get("promptTokenCount", 0)), int(usage.get("candidatesTokenCount", 0)) + int(usage.get("thoughtsTokenCount", 0))
        price_in, price_out = AUDIO_PRICES.get(self.model, AUDIO_PRICES[GEMINI_MODEL])   # an unknown model is priced like the default: the log can be wrong, the call is not stopped
        return Heard(text, prompt, output, (prompt * price_in + output * price_out) / 1_000_000, time.perf_counter() - started)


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
        heard = transcriber.transcribe(audio, mime)
    except TranscriptionError as error:
        log.warning("voice: the transcription failed (%s)", error)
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


__all__ = ["AUDIO_NOT_UNDERSTOOD", "GeminiTranscriber", "Heard", "Outcome", "Transcriber", "TranscriptionError", "classify", "from_env", "is_voice", "listen", "prepare"]
